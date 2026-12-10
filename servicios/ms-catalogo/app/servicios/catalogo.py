import time

from opentelemetry import trace

from app.errores import FiltroInvalido
from app.esquemas import ProductoActualizar, ProductoCrear, ProductoReemplazar
from app.metricas import (
    catalogo_consulta_duracion_segundos,
    catalogo_productos_activos,
    catalogo_productos_creados_total,
)
from app.repositorios.sql import RepositorioCatalogo

tracer = trace.get_tracer("mercadoandino.ms-catalogo")


class ServicioCatalogo:
    def __init__(self, repo: RepositorioCatalogo, maximo: int) -> None:
        self._repo = repo
        self._maximo = maximo
        catalogo_productos_activos.set(self._repo.contar_activos())

    def ping(self) -> None:
        self._repo.ping()

    def listar(
        self,
        categoria,
        q,
        precio_min,
        precio_max,
        incluir_inactivos,
        limite,
        desplazamiento,
    ):
        if (
            precio_min is not None
            and precio_max is not None
            and precio_min > precio_max
        ):
            raise FiltroInvalido("precio_min no puede ser mayor que precio_max")
        if limite > self._maximo:
            raise FiltroInvalido(f"limite supera el maximo permitido ({self._maximo})")
        inicio = time.perf_counter()
        resultado = self._repo.listar(
            categoria,
            q,
            precio_min,
            precio_max,
            incluir_inactivos,
            limite,
            desplazamiento,
        )
        catalogo_consulta_duracion_segundos.observe(time.perf_counter() - inicio)
        return resultado

    def obtener(self, sku: str):
        return self._repo.obtener(sku)

    def crear(self, datos: ProductoCrear):
        with tracer.start_as_current_span("catalogo.crear") as span:
            span.set_attribute("catalogo.categoria", datos.categoria)
            producto = self._repo.crear(datos.model_dump())
            catalogo_productos_creados_total.labels(categoria=producto.categoria).inc()
            catalogo_productos_activos.set(self._repo.contar_activos())
            return producto

    def reemplazar(self, sku: str, datos: ProductoReemplazar):
        return self._repo.reemplazar(sku, datos.model_dump())

    def actualizar(self, sku: str, datos: ProductoActualizar):
        return self._repo.actualizar(sku, datos.model_dump(exclude_unset=True))

    def eliminar(self, sku: str) -> None:
        self._repo.desactivar(sku)
        catalogo_productos_activos.set(self._repo.contar_activos())

    def restaurar(self, sku: str):
        producto = self._repo.restaurar(sku)
        catalogo_productos_activos.set(self._repo.contar_activos())
        return producto
