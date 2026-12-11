"""Observabilidad (semana 6): registros JSON correlacionados, trazas y métricas.

- Registros: structlog en JSON por salida estándar, cada línea con ``servicio``,
  ``request_id``, ``trace_id`` y ``span_id``. Un filtro censura datos prohibidos
  (tokens, tarjetas, documentos, correos...): un pago maneja datos sensibles.
- Trazas: OpenTelemetry con ``service.name`` = ``ms-pagos``,
  ``service.version`` = 2.0.0 y ``deployment.environment`` = el entorno. Se envían
  por OTLP al Collector solo si hay ``PAGOS_OTLP_ENDPOINT``.
- Métricas: proveedor OpenTelemetry leído por Prometheus en ``GET /metrics``.

Los proveedores de OpenTelemetry son globales y solo se fijan una vez por proceso.
"""

import logging
import time
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

import structlog
from fastapi import FastAPI, Request, Response
from opentelemetry import metrics, trace
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanProcessor

NOMBRE_SERVICIO = "ms-pagos"
VERSION_SERVICIO = "2.0.0"

# Datos que JAMÁS deben salir en un registro (Ley 1581 de 2012 y PCI DSS para tarjetas).
CLAVES_PROHIBIDAS = {
    "password", "contrasena", "token", "authorization", "tarjeta", "numero_tarjeta",
    "pan", "cvv", "cvc", "documento", "correo", "email", "telefono", "secret",
}  # fmt: skip

RUTAS_SIN_REGISTRO = {"/health", "/health/live", "/health/ready", "/metrics"}

_proveedor_trazas: TracerProvider | None = None
_proveedor_metricas: MeterProvider | None = None


# --- Registros ------------------------------------------------------------------


def _censurar(
    _logger: Any, _metodo: str, evento: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    for clave in list(evento):
        if clave.lower() in CLAVES_PROHIBIDAS:
            evento[clave] = "***"
    return evento


def configurar_registros(nivel: str = "INFO") -> None:
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,  # PRIMERO: hereda el contexto de la petición
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _censurar,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(logging, nivel)),
        cache_logger_on_first_use=False,
    )


def instalar_correlacion(app: FastAPI) -> None:
    """Middleware: ``X-Request-Id`` (se respeta el recibido o se crea uno) y la línea
    de registro de cada petición con ``ruta``, ``estado`` y ``duracion_ms``."""
    log = structlog.get_logger()

    @app.middleware("http")
    async def correlacion(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        inicio = time.perf_counter()
        cid = request.headers.get("X-Request-Id") or uuid.uuid4().hex
        ctx = trace.get_current_span().get_span_context()
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            servicio=NOMBRE_SERVICIO,
            request_id=cid,
            trace_id=format(ctx.trace_id, "032x"),
            span_id=format(ctx.span_id, "016x"),
        )
        respuesta = await call_next(request)
        respuesta.headers["X-Request-Id"] = cid
        if request.url.path not in RUTAS_SIN_REGISTRO:
            log.info(
                "peticion",
                ruta=request.url.path,
                metodo=request.method,
                estado=respuesta.status_code,
                duracion_ms=round((time.perf_counter() - inicio) * 1000, 2),
            )
        return respuesta


# --- Trazas y métricas ------------------------------------------------------------


def _recurso(entorno: str) -> Resource:
    return Resource.create(
        {
            "service.name": NOMBRE_SERVICIO,
            "service.version": VERSION_SERVICIO,
            "deployment.environment": entorno,
        }
    )


def configurar_trazas(
    entorno: str,
    otlp_endpoint: str | None,
    exportador: SpanExporter | None = None,
    procesador: SpanProcessor | None = None,
) -> TracerProvider:
    """Proveedor de trazas. Con ``otlp_endpoint`` exporta por OTLP/gRPC en lotes.

    ``exportador``/``procesador`` solo se inyectan en las pruebas.
    """
    global _proveedor_trazas
    if _proveedor_trazas is None:
        _proveedor_trazas = TracerProvider(resource=_recurso(entorno))
        trace.set_tracer_provider(_proveedor_trazas)
        if exportador is None and otlp_endpoint:
            # import tardío: las pruebas no necesitan el exportador gRPC
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

            exportador = OTLPSpanExporter(endpoint=otlp_endpoint, insecure=True)
        if exportador is not None:
            _proveedor_trazas.add_span_processor(BatchSpanProcessor(exportador))
    if procesador is not None:
        _proveedor_trazas.add_span_processor(procesador)
    return _proveedor_trazas


def configurar_metricas(entorno: str) -> MeterProvider:
    """Métricas OpenTelemetry expuestas en formato Prometheus (``GET /metrics``)."""
    global _proveedor_metricas
    if _proveedor_metricas is None:
        _proveedor_metricas = MeterProvider(
            resource=_recurso(entorno), metric_readers=[PrometheusMetricReader()]
        )
        metrics.set_meter_provider(_proveedor_metricas)
    return _proveedor_metricas
