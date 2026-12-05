"""Simulador de bff-web (A05, puerto 8080): la API del canal web y móvil.

No decide nada: no calcula totales ni valida stock. Agrega (ficha = catálogo + inventario en
paralelo), reformatea a la medida del canal y reenvía las compras a ms-pedidos con el MISMO
token del usuario y la MISMA Idempotency-Key.
"""

import asyncio
import time
from collections.abc import Callable
from typing import Annotated, Any, Literal

import httpx
from fastapi import FastAPI, Header, Path, Query
from pydantic import BaseModel, Field, StringConstraints
from pydantic.types import Strict
from pydantic_settings import SettingsConfigDict

from simulador.comun import (
    ERRORES_SEGURIDAD,
    Circuito,
    ConfiguracionComun,
    Dependencia,
    ErrorHttp,
    TokenDeServicio,
    Usuario,
    crear_base,
    errores,
    llamar,
    requiere,
    segmento,
)

MENSAJES = {
    "CONFIRMADO": "Compra confirmada",
    "CANCELADO": "Compra cancelada",
    "ANULADO": "Compra anulada",
}


class Configuracion(ConfiguracionComun):
    model_config = SettingsConfigDict(env_prefix="BFF_", extra="ignore")
    url_catalogo: str = "http://ms-catalogo/api/v1"
    url_inventario: str = "http://ms-inventario/api/v1"
    url_pedidos: str = "http://ms-pedidos/api/v1"
    url_token: str = "http://keycloak:8090/realms/mercadoandino/protocol/openid-connect/token"
    cliente_id: str = "bff-web"
    cliente_secreto: str = ""  # del Secret bff-web-secret
    # Presupuesto de timeouts: el BFF espera a pedidos 8 s (pedidos espera 3 s a cada dependencia)
    lectura_pedidos_segundos: float = Field(default=8.0, gt=0, le=30)
    # Parcial 3: circuito hacia inventario. El caos E2 mostró que, sin él, cada ficha y cada catálogo
    # degradado esperaba los 2 s del timeout de conexión mientras inventario estaba caído.
    breaker_fallos: int = Field(default=5, ge=1, le=100)
    breaker_reset_segundos: float = Field(default=10.0, gt=0, le=600)


SkuRuta = Annotated[str, Path(min_length=3, max_length=20)]
IdRuta = Annotated[str, Path(min_length=1, max_length=64)]
ClaveIdempotencia = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


class Ficha(BaseModel):
    """Esquema propio del canal: sin reservadas, bodega ni identificadores internos."""

    sku: str
    nombre: str
    categoria: str
    precio: str
    disponible: int | None
    degradado: bool = False


class CompraSolicitud(BaseModel):
    sku: Annotated[str, StringConstraints(min_length=3, max_length=20), Strict()]
    unidades: Annotated[int, Field(ge=1, le=1000), Strict()]
    # Validar la FORMA de la entrada no es decidir: las reglas (stock, monto) las aplica pedidos
    medio_pago: Literal["tarjeta", "pse", "efectivo"]


class CompraModificar(BaseModel):
    nota_entrega: Annotated[str, StringConstraints(min_length=1, max_length=200), Strict()]


class CompraRespuesta(BaseModel):
    pedido_id: str
    total: str
    estado: str
    mensaje: str


def _compra(pedido: dict[str, Any]) -> dict[str, Any]:
    """Reduce el pedido a lo que el canal necesita (sin reserva_id ni autorizacion_id)."""
    estado = str(pedido["estado"])
    return {
        "pedido_id": pedido["pedido_id"],
        "total": str(pedido["total"]),
        "estado": estado,
        "mensaje": MENSAJES.get(estado, estado),
    }


def crear_app(
    config: Configuracion | None = None, reloj: Callable[[], float] = time.monotonic, **opciones: Any
) -> FastAPI:
    config = config or Configuracion()
    catalogo = Dependencia("ms-catalogo", config.url_catalogo)
    # Con el circuito abierto la ficha falla en milisegundos y el catálogo se degrada sin esperar a nadie
    hacia_inventario = Circuito(config.breaker_fallos, config.breaker_reset_segundos, reloj)
    inventario = Dependencia("ms-inventario", config.url_inventario, hacia_inventario)
    pedidos = Dependencia("ms-pedidos", config.url_pedidos)

    def estado_circuitos() -> dict[str, Any]:
        return {"circuitos": {"ms-inventario": hacia_inventario.estado}}

    app = crear_base("bff-web", "BFF web", config, diagnostico_extra=estado_circuitos, **opciones)
    tokens = TokenDeServicio(config.url_token, config.cliente_id, config.cliente_secreto)
    timeout_pedidos = httpx.Timeout(connect=2.0, read=config.lectura_pedidos_segundos, write=2.0, pool=1.0)

    async def producto(sku: str) -> dict[str, Any]:
        respuesta = await llamar(app.state.http, catalogo, "GET", f"/productos/{segmento(sku)}")
        if respuesta.status_code == 404:
            raise ErrorHttp(404, f"No existe el producto con SKU {sku}")
        if respuesta.status_code != 200:
            raise ErrorHttp(502, "ms-catalogo respondio mal")
        return dict(respuesta.json())

    async def disponible(sku: str) -> int:
        token = await tokens.obtener(app.state.http)  # el canal es público: usa el token del BFF
        respuesta = await llamar(app.state.http, inventario, "GET", f"/existencias/{segmento(sku)}", token=token)
        if respuesta.status_code == 404:
            return 0  # el producto existe pero nunca se le cargó stock
        if respuesta.status_code != 200:
            raise ErrorHttp(502, "ms-inventario respondio mal")
        return int(respuesta.json()["disponible"])

    async def disponibles() -> dict[str, int]:
        """Unidades disponibles de TODO el inventario, recorriendo su listado en páginas de 100.

        Parcial 3: antes el catálogo pedía el inventario de cada SKU por separado (N+1 llamadas por
        página). Con la carga de Locust el BFF y el inventario se quedaban sin CPU; ahora es una
        llamada por cada 100 existencias.
        """
        token = await tokens.obtener(app.state.http)
        unidades: dict[str, int] = {}
        desplazamiento = 0
        while True:
            respuesta = await llamar(
                app.state.http,
                inventario,
                "GET",
                "/existencias",
                token=token,
                params={"limite": 100, "desplazamiento": desplazamiento},
            )
            if respuesta.status_code != 200:
                raise ErrorHttp(502, "ms-inventario respondio mal")
            filas = list(respuesta.json())
            unidades.update({fila["sku"]: int(fila["disponible"]) for fila in filas})
            desplazamiento += len(filas)
            if not filas or desplazamiento >= int(respuesta.headers.get("X-Total-Count", "0")):
                return unidades

    def ficha(datos: dict[str, Any], unidades: int | None) -> dict[str, Any]:
        return {
            "sku": datos["sku"],
            "nombre": datos["nombre"],
            "categoria": datos["categoria"],
            "precio": str(datos["precio"]),
            "disponible": unidades,
            "degradado": unidades is None,
        }

    async def reenviar(metodo: str, ruta: str, usuario: Usuario, **kwargs: Any) -> httpx.Response:
        """Reenvía a ms-pedidos con el token del usuario. 503/504 de pedidos ya nombran al culpable:
        se propagan tal cual (no se tapan con un 502)."""
        respuesta = await llamar(
            app.state.http,
            pedidos,
            metodo,
            ruta,
            token=usuario.token,
            timeout=timeout_pedidos,
            aceptar_5xx=frozenset({503, 504}),
            **kwargs,
        )
        if respuesta.status_code < 400:
            return respuesta
        try:
            cuerpo = dict(respuesta.json())
        except ValueError:
            cuerpo = {}
        detalle = cuerpo.pop("detail", None)
        if respuesta.status_code == 422 or not isinstance(detalle, str):
            # El BFF ya validó la forma: si pedidos igual la rechaza, el que respondió mal es pedidos
            raise ErrorHttp(502, "ms-pedidos respondio mal")
        cabeceras = {k: v for k, v in respuesta.headers.items() if k.lower() in {"retry-after", "www-authenticate"}}
        # 404, 409 y 402 son del negocio (y 503/504 ya traen el nombre del servicio caído): se propagan
        raise ErrorHttp(respuesta.status_code, detalle, extra=cuerpo, cabeceras=cabeceras)

    @app.get("/bff/v1/fichas/{sku}", response_model=Ficha, responses=errores(404, 502, 503, 504), tags=["fichas"])
    async def obtener_ficha(sku: SkuRuta) -> dict[str, Any]:
        # Catálogo e inventario A LA VEZ: la latencia es la de la llamada más lenta
        datos, unidades = await asyncio.gather(producto(sku), disponible(sku))
        return ficha(datos, unidades)

    @app.get("/bff/v1/catalogo", response_model=list[Ficha], responses=errores(502, 503, 504), tags=["fichas"])
    async def catalogo_canal(
        categoria: Annotated[str | None, Query(max_length=60)] = None,
        limite: Annotated[int, Query(ge=1, le=20)] = 20,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"limite": limite}
        if categoria is not None:
            params["categoria"] = categoria
        respuesta = await llamar(app.state.http, catalogo, "GET", "/productos", params=params)
        if respuesta.status_code != 200:
            raise ErrorHttp(502, "ms-catalogo respondio mal")
        productos = list(respuesta.json())
        # Degradación elegante: si el inventario falla (o responde algo que no se entiende), las fichas
        # salen con disponible=null y degradado=true; el catálogo NO se cae por culpa del inventario.
        try:
            unidades: dict[str, int] | None = await disponibles()
        except (ErrorHttp, KeyError, TypeError, ValueError):
            unidades = None
        # Un SKU sin existencia registrada tiene 0 unidades (igual que el 404 en la ficha)
        return [ficha(p, None if unidades is None else unidades.get(p["sku"], 0)) for p in productos]

    @app.post(
        "/bff/v1/compras",
        status_code=201,
        response_model=CompraRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(402, 404, 409, 502, 504)},
        tags=["compras"],
    )
    async def comprar(
        entrada: CompraSolicitud,
        usuario: Annotated[Usuario, requiere("pedidos:crear")],
        clave: ClaveIdempotencia = None,
    ) -> dict[str, Any]:
        cabeceras = {"Idempotency-Key": clave} if clave is not None else {}
        respuesta = await reenviar("POST", "/pedidos", usuario, json=entrada.model_dump(), cabeceras=cabeceras)
        return _compra(respuesta.json())

    @app.get(
        "/bff/v1/compras",
        response_model=list[CompraRespuesta],
        responses=errores(401, 403, 502, 503, 504),
        tags=["compras"],
    )
    async def listar_compras(usuario: Annotated[Usuario, requiere("pedidos:leer")]) -> list[dict[str, Any]]:
        respuesta = await reenviar("GET", "/pedidos", usuario)
        return [_compra(p) for p in respuesta.json()]

    @app.get(
        "/bff/v1/compras/{pedido_id}",
        response_model=CompraRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404, 502, 504)},
        tags=["compras"],
    )
    async def obtener_compra(
        pedido_id: IdRuta, usuario: Annotated[Usuario, requiere("pedidos:leer")]
    ) -> dict[str, Any]:
        respuesta = await reenviar("GET", f"/pedidos/{segmento(pedido_id)}", usuario)
        return _compra(respuesta.json())

    @app.patch(
        "/bff/v1/compras/{pedido_id}",
        response_model=CompraRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404, 409, 502, 504)},
        tags=["compras"],
    )
    async def modificar_compra(
        pedido_id: IdRuta, entrada: CompraModificar, usuario: Annotated[Usuario, requiere("pedidos:crear")]
    ) -> dict[str, Any]:
        respuesta = await reenviar("PATCH", f"/pedidos/{segmento(pedido_id)}", usuario, json=entrada.model_dump())
        return _compra(respuesta.json())

    @app.put(
        "/bff/v1/compras/{pedido_id}/cancelacion",
        response_model=CompraRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404, 502, 504)},
        tags=["compras"],
    )
    async def cancelar_compra(
        pedido_id: IdRuta, usuario: Annotated[Usuario, requiere("pedidos:cancelar")]
    ) -> dict[str, Any]:
        respuesta = await reenviar("PUT", f"/pedidos/{segmento(pedido_id)}/cancelacion", usuario)
        return _compra(respuesta.json())

    @app.delete(
        "/bff/v1/compras/{pedido_id}",
        status_code=204,
        responses={**ERRORES_SEGURIDAD, **errores(404, 502, 504)},
        tags=["compras"],
    )
    async def borrar_compra(pedido_id: IdRuta, usuario: Annotated[Usuario, requiere("pedidos:cancelar")]) -> None:
        await reenviar("DELETE", f"/pedidos/{segmento(pedido_id)}", usuario)

    return app
