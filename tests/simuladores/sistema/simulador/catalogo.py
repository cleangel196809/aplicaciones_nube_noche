"""Simulador de ms-catalogo (A01, puerto 8001).

Leer es público (cualquiera ve el catálogo); crear y modificar piden catalogo:escribir y borrar
pide catalogo:eliminar. Borrar es lógico: el producto queda inactivo y se puede restaurar.
"""

from decimal import Decimal
from typing import Annotated, Any

from fastapi import FastAPI, Path, Query, Response
from pydantic import BaseModel, Field, StringConstraints, field_serializer
from pydantic.types import Strict
from pydantic_settings import SettingsConfigDict

from simulador.comun import ERRORES_SEGURIDAD, ConfiguracionComun, ErrorHttp, Usuario, crear_base, errores, requiere
from simulador.datos import SEMILLAS


class Configuracion(ConfiguracionComun):
    model_config = SettingsConfigDict(env_prefix="CATALOGO_", extra="ignore")
    pagina_tamano_maximo: int = Field(default=100, ge=1, le=200)


# Strict: "true" o 1 no cuelan como texto; un booleano donde va un número es un 422
Sku = Annotated[str, StringConstraints(min_length=3, max_length=20), Strict()]
Nombre = Annotated[str, StringConstraints(min_length=1, max_length=120), Strict()]
Categoria = Annotated[str, StringConstraints(min_length=1, max_length=60), Strict()]
Precio = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2, allow_inf_nan=False)]
SkuRuta = Annotated[str, Path(min_length=3, max_length=20)]


class ProductoCrear(BaseModel):
    sku: Sku
    nombre: Nombre
    precio: Precio
    categoria: Categoria


class ProductoReemplazar(BaseModel):
    """PUT reemplaza todo menos el sku (va en la ruta)."""

    nombre: Nombre
    precio: Precio
    categoria: Categoria


class ProductoParcial(BaseModel):
    """PATCH: solo cambia lo que llega."""

    nombre: Nombre | None = None
    precio: Precio | None = None
    categoria: Categoria | None = None


class ProductoRespuesta(BaseModel):
    sku: str
    nombre: str
    precio: Decimal
    categoria: str
    activo: bool = True

    @field_serializer("precio")
    def _precio_con_dos_decimales(self, precio: Decimal) -> str:
        return f"{precio:.2f}"  # el dinero viaja como texto: sin errores de coma flotante


def crear_app(config: Configuracion | None = None, **opciones: Any) -> FastAPI:
    config = config or Configuracion()
    app = crear_base("ms-catalogo", "Catálogo", config, **opciones)
    productos: dict[str, dict[str, Any]] = {}
    if config.cargar_datos_ejemplo:
        for semilla in SEMILLAS:
            productos[semilla.sku] = {
                "sku": semilla.sku,
                "nombre": semilla.nombre,
                "precio": semilla.precio,
                "categoria": semilla.categoria,
                "activo": True,
            }

    def buscar(sku: str) -> dict[str, Any]:
        producto = productos.get(sku)
        if producto is None or not producto["activo"]:
            raise ErrorHttp(404, f"No existe el producto con SKU {sku}")
        return producto

    # Las rutas son "async def": corren en el único hilo del bucle de eventos, así que dos
    # peticiones nunca modifican el diccionario a la vez.

    @app.get("/api/v1/productos", response_model=list[ProductoRespuesta], tags=["productos"])
    async def listar(
        response: Response,
        categoria: Annotated[str | None, Query(max_length=60)] = None,
        limite: Annotated[int, Query(ge=1, le=config.pagina_tamano_maximo)] = 20,
        desplazamiento: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    ) -> list[dict[str, Any]]:
        activos = [p for p in productos.values() if p["activo"] and categoria in (None, p["categoria"])]
        response.headers["X-Total-Count"] = str(len(activos))
        return activos[desplazamiento : desplazamiento + limite]

    @app.get("/api/v1/productos/{sku}", response_model=ProductoRespuesta, responses=errores(404), tags=["productos"])
    async def obtener(sku: SkuRuta) -> dict[str, Any]:
        return buscar(sku)

    @app.post(
        "/api/v1/productos",
        status_code=201,
        response_model=ProductoRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(409)},
        tags=["productos"],
    )
    async def crear(
        entrada: ProductoCrear,
        response: Response,
        _usuario: Annotated[Usuario, requiere("catalogo:escribir")],
    ) -> dict[str, Any]:
        if entrada.sku in productos:
            raise ErrorHttp(409, f"Ya existe el producto con SKU {entrada.sku}")
        productos[entrada.sku] = {**entrada.model_dump(), "activo": True}
        response.headers["Location"] = f"/api/v1/productos/{entrada.sku}"
        return productos[entrada.sku]

    @app.put(
        "/api/v1/productos/{sku}",
        response_model=ProductoRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["productos"],
    )
    async def reemplazar(
        sku: SkuRuta,
        entrada: ProductoReemplazar,
        _usuario: Annotated[Usuario, requiere("catalogo:escribir")],
    ) -> dict[str, Any]:
        producto = buscar(sku)  # PUT no crea: si no existe es 404
        producto.update(entrada.model_dump())
        return producto

    @app.patch(
        "/api/v1/productos/{sku}",
        response_model=ProductoRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["productos"],
    )
    async def modificar(
        sku: SkuRuta,
        entrada: ProductoParcial,
        _usuario: Annotated[Usuario, requiere("catalogo:escribir")],
    ) -> dict[str, Any]:
        producto = buscar(sku)
        cambios = {campo: valor for campo, valor in entrada.model_dump(exclude_unset=True).items() if valor is not None}
        producto.update(cambios)
        return producto

    @app.delete(
        "/api/v1/productos/{sku}", status_code=204, responses={**ERRORES_SEGURIDAD, **errores(404)}, tags=["productos"]
    )
    async def eliminar(sku: SkuRuta, _usuario: Annotated[Usuario, requiere("catalogo:eliminar")]) -> None:
        buscar(sku)["activo"] = False  # borrado lógico: el historial de pedidos sigue apuntando al SKU

    @app.post(
        "/api/v1/productos/{sku}/restauracion",
        response_model=ProductoRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["productos"],
    )
    async def restaurar(sku: SkuRuta, _usuario: Annotated[Usuario, requiere("catalogo:eliminar")]) -> dict[str, Any]:
        producto = productos.get(sku)
        if producto is None:
            raise ErrorHttp(404, f"No existe el producto con SKU {sku}")
        producto["activo"] = True  # restaurar dos veces deja lo mismo (idempotente)
        return producto

    return app
