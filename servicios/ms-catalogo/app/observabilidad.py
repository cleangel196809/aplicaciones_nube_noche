import logging
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

import structlog
from fastapi import FastAPI, Request, Response
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter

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


def _censurar(
    _logger, _metodo, evento: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for clave in list(evento):
        if clave.lower() in CLAVES_PROHIBIDAS:
            evento[clave] = "***"
    return evento


def configurar_registros(nivel: str = "INFO") -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _censurar,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, nivel)),
        cache_logger_on_first_use=False,
    )


def instalar_correlacion(app: FastAPI, servicio: str, replica: str = "") -> None:
    log = structlog.get_logger()

    @app.middleware("http")
    async def correlacion(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        cid = request.headers.get("X-Request-Id") or uuid.uuid4().hex
        ctx = trace.get_current_span().get_span_context()
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            servicio=servicio,
            request_id=cid,
            trace_id=format(ctx.trace_id, "032x"),
            span_id=format(ctx.span_id, "016x"),
        )
        if replica:
            structlog.contextvars.bind_contextvars(replica=replica)
        respuesta = await call_next(request)
        respuesta.headers["X-Request-Id"] = cid
        if ctx.is_valid:
            respuesta.headers["X-Trace-Id"] = format(ctx.trace_id, "032x")
        if replica:
            respuesta.headers["X-Replica"] = replica
        if request.url.path not in (
            "/health",
            "/health/live",
            "/health/ready",
            "/metrics",
        ):
            log.info(
                "peticion",
                ruta=request.url.path,
                metodo=request.method,
                estado=respuesta.status_code,
            )
        return respuesta


def configurar_trazas(
    servicio: str,
    version: str,
    entorno: str,
    endpoint: str,
    exportador: SpanExporter | None = None,
) -> TracerProvider:
    recurso = Resource.create(
        {
            "service.name": servicio,
            "service.version": version,
            "deployment.environment": entorno,
        }
    )
    proveedor = TracerProvider(resource=recurso)
    if exportador is None and endpoint:
        exportador = OTLPSpanExporter(endpoint=endpoint, insecure=True)
    if exportador is not None:
        proveedor.add_span_processor(BatchSpanProcessor(exportador))
    trace.set_tracer_provider(proveedor)
    return proveedor
