"""ms-pagos · MercadoAndino.

Antes de cargar cualquier instrumentación se activa la convención semántica
ESTABLE de OpenTelemetry para HTTP: las métricas llevan ``http_route`` (la
plantilla, p. ej. ``/api/v1/autorizaciones/{autorizacion_id}``) en vez de la ruta
concreta con el id, que crearía una serie nueva en Prometheus por cada pago.
"""

import os

os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "http")
