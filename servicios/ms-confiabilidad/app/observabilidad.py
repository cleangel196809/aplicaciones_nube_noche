"""Registros estructurados, correlación y trazas (semana 6) + filtro de datos prohibidos."""

import logging
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

import structlog
from fastapi import FastAPI, Request, Response
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

# Datos que JAMÁS deben salir en un registro (Ley 1581 de 2012: protección de datos personales).
CLAVES_PROHIBIDAS = {
    "password",
    "contrasena",
    "token",
    "authorization",
    "tarjeta",
    "cvv",
    "documento",
    "correo",
    "email",
    "telefono",
    "secret",
}

# Rutas de salud y métricas: se consultan cada pocos segundos y llenarían el registro de ruido
RUTAS_SILENCIOSAS = ("/health", "/health/live", "/health/ready", "/metrics")


def _censurar(_logger: Any, _metodo: str, evento: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    """Procesador de structlog: si una clave está prohibida, su valor se cambia por '***'."""
    for clave in list(evento):
        if clave.lower() in CLAVES_PROHIBIDAS:
            evento[clave] = "***"
    return evento


def configurar_registros(nivel: str = "INFO") -> None:
    """Deja structlog escribiendo JSON por la salida estándar (lo recoge Docker/Loki)."""
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,  # PRIMERO: hereda request_id y trace_id de la petición
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _censurar,  # antes de renderizar: nada prohibido llega al JSON
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, nivel)),
        cache_logger_on_first_use=False,
    )


def instalar_correlacion(app: FastAPI, servicio: str) -> None:
    """Middleware: cada petición recibe (o crea) un X-Request-Id y lo deja en todos sus registros."""
    log = structlog.get_logger()

    @app.middleware("http")
    async def correlacion(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # Si el BFF ya mandó un X-Request-Id se RESPETA, para poder seguir la petición entre servicios
        cid = request.headers.get("X-Request-Id") or uuid.uuid4().hex
        # El tramo actual lo crea la instrumentación de OpenTelemetry (si no está activa, queda en ceros)
        ctx = trace.get_current_span().get_span_context()
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            servicio=servicio,
            request_id=cid,
            trace_id=format(ctx.trace_id, "032x"),
            span_id=format(ctx.span_id, "016x"),
        )
        respuesta = await call_next(request)
        respuesta.headers["X-Request-Id"] = cid
        if request.url.path not in RUTAS_SILENCIOSAS:
            log.info("peticion", ruta=request.url.path, metodo=request.method, estado=respuesta.status_code)
        return respuesta


def configurar_trazas(
    servicio: str,
    version: str,
    entorno: str,
    endpoint: str,
    exportador: SpanExporter | None = None,
) -> TracerProvider:
    """Proveedor de trazas. `exportador` solo se inyecta en pruebas (en memoria, sin red)."""
    recurso = Resource.create({"service.name": servicio, "service.version": version, "deployment.environment": entorno})
    proveedor = TracerProvider(resource=recurso)
    if exportador is None:  # import tardío: las pruebas no necesitan el exportador gRPC
        from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

        exportador = OTLPSpanExporter(endpoint=endpoint, insecure=endpoint.startswith("http://"))
    # BatchSpanProcessor exporta en lotes y en segundo plano: no frena la petición del usuario
    proveedor.add_span_processor(BatchSpanProcessor(exportador))
    trace.set_tracer_provider(proveedor)
    return proveedor
