"""Las tres métricas propias de ms-pagos (nombres exactos de CONVENCIONES-P2 §6).

Atributos de BAJA cardinalidad: solo ``resultado`` (un conjunto pequeño y fijo).
NUNCA ``sku``, ``autorizacion_id``, ``usuario`` ni ``trace_id``: cada valor
distinto crea una serie nueva en Prometheus y lo hace explotar.

Los instrumentos se crean de forma perezosa para que tomen el proveedor
configurado en el arranque (``observabilidad.configurar_metricas``).
"""

from functools import lru_cache

from opentelemetry import metrics

# Valores permitidos del atributo «resultado».
RESULTADOS = {
    "autorizada",  # 201
    "repetida",  # 201 por reintento con la misma Idempotency-Key
    "rechazada",  # 402: supera PAGOS_MONTO_MAXIMO
    "sin_stock",  # 409
    "no_encontrado",  # 404
    "error_dependencia",  # 403/502/503/504 por catálogo o inventario
}


@lru_cache
def _medidor() -> metrics.Meter:
    return metrics.get_meter("mercadoandino.pagos", "2.0.0")


@lru_cache
def autorizaciones_total() -> metrics.Counter:
    """1. Contador de NEGOCIO (solo crece): autorizaciones por resultado."""
    return _medidor().create_counter(
        "pagos_autorizaciones_total", description="Autorizaciones de pago por resultado"
    )


@lru_cache
def autorizacion_duracion() -> metrics.Histogram:
    """2. Histograma de duración: alimenta la latencia p50/p95 (método RED) y el SLI."""
    # Sin «unit»: el exportador Prometheus le agregaría «_seconds» y el nombre dejaría
    # de ser el exacto de la convención. Las fronteras están en segundos e incluyen
    # 0.3 s, el umbral del SLO de latencia.
    return _medidor().create_histogram(
        "pagos_autorizacion_duracion_segundos",
        description="Duración de POST /api/v1/autorizaciones, en segundos",
        explicit_bucket_boundaries_advisory=[0.01, 0.025, 0.05, 0.1, 0.25, 0.3, 0.5, 1, 2.5, 5],
    )


@lru_cache
def autorizaciones_en_curso() -> metrics.UpDownCounter:
    """3. Medidor de algo VIVO (sube y baja): autorizaciones procesándose ahora."""
    return _medidor().create_up_down_counter(
        "pagos_autorizaciones_en_curso", description="Autorizaciones en proceso"
    )
