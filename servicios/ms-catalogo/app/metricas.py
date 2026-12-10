from prometheus_client import Counter, Gauge, Histogram

catalogo_productos_creados_total = Counter(
    "catalogo_productos_creados_total",
    "Total de productos creados en ms-catalogo",
    ["categoria"],
)
catalogo_consulta_duracion_segundos = Histogram(
    "catalogo_consulta_duracion_segundos",
    "Duracion de las consultas de listado en ms-catalogo",
)
catalogo_productos_activos = Gauge(
    "catalogo_productos_activos",
    "Cantidad actual de productos activos en ms-catalogo",
)
