"""Los tres instrumentos que exige la semana 6 (nombres fijos y atributos de baja cardinalidad).

- Contador de NEGOCIO: solo crece (cuántos escenarios se han calculado).
- Histograma: cuánto tarda un cálculo (alimenta p50/p95 del método RED).
- Medidor (up-down counter): cuántos escenarios hay guardados ahora (sube y baja).

REGLA: los atributos son FINITOS (por ejemplo `operacion`). Jamás un id, un nombre de
escenario, un usuario o un trace_id: cada valor distinto crearía una serie nueva en Prometheus.
"""

from opentelemetry import metrics

# El lector de Prometheus convierte los instrumentos al formato de texto que se sirve en /metrics
from opentelemetry.exporter.prometheus import PrometheusMetricReader
from opentelemetry.sdk.metrics import MeterProvider

medidor = metrics.get_meter("mercadoandino.confiabilidad")

# 1. Contador de negocio (nombre exacto del contrato compartido)
escenarios_calculados = medidor.create_counter(
    "confiabilidad_escenarios_calculados_total",
    description="Escenarios calculados, por operacion (crear, reemplazar, actualizar, consultar)",
)

# 2. Histograma de duración en segundos; los buckets están en escala de segundos (cálculo muy rápido)
duracion_calculo = medidor.create_histogram(
    "confiabilidad_calculo_duracion_segundos",
    description="Duracion del calculo de un escenario",
    explicit_bucket_boundaries_advisory=[0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0],
)

# 3. Medidor de algo VIVO: sube al crear y baja al borrar
escenarios_guardados = medidor.create_up_down_counter(
    "confiabilidad_escenarios_guardados",
    description="Escenarios guardados actualmente",
)

# El proveedor global solo se puede fijar UNA vez por proceso; esta bandera evita repetirlo
_configurado = False


def configurar_metricas() -> None:
    """Conecta los instrumentos con Prometheus. Se llama una vez al crear la app."""
    global _configurado
    if _configurado:
        return
    # PrometheusMetricReader se registra solo en el registro global de prometheus_client (el de /metrics)
    metrics.set_meter_provider(MeterProvider(metric_readers=[PrometheusMetricReader()]))
    _configurado = True
