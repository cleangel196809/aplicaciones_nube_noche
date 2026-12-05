"""Simulador de ms-pagos (A03, puerto 8004).

total = precio (lo pregunta a ms-catalogo) × unidades. Si supera PAGOS_MONTO_MAXIMO: 402.
Sin reserva_id también revisa el disponible en ms-inventario (con SU token de servicio).
Con la misma Idempotency-Key devuelve la misma autorización y no cobra dos veces.
"""

import asyncio
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Header, Path, Query, Response
from pydantic import BaseModel, Field, StringConstraints, field_serializer
from pydantic.types import Strict
from pydantic_settings import SettingsConfigDict

from simulador.comun import (
    ERRORES_SEGURIDAD,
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


class Configuracion(ConfiguracionComun):
    model_config = SettingsConfigDict(env_prefix="PAGOS_", extra="ignore")
    monto_maximo: Decimal = Decimal("1000000.00")
    url_catalogo: str = "http://ms-catalogo/api/v1"
    url_inventario: str = "http://ms-inventario/api/v1"
    url_token: str = "http://keycloak:8090/realms/mercadoandino/protocol/openid-connect/token"
    cliente_id: str = "ms-pagos"
    cliente_secreto: str = ""  # llega del Secret ms-pagos-secret al desplegar; nunca del repositorio


IdRuta = Annotated[str, Path(min_length=1, max_length=64)]
ClaveIdempotencia = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


class AutorizacionCrear(BaseModel):
    sku: Annotated[str, StringConstraints(min_length=3, max_length=20), Strict()]
    unidades: Annotated[int, Field(ge=1, le=1000), Strict()]
    medio_pago: Literal["tarjeta", "pse", "efectivo"]
    # Opcional (cambio compatible): si viene, pedidos ya reservó y no se consulta el disponible
    reserva_id: Annotated[str, StringConstraints(min_length=1, max_length=64), Strict()] | None = None


class AutorizacionRespuesta(BaseModel):
    autorizacion_id: str
    sku: str
    unidades: int
    total: Decimal
    estado: Literal["AUTORIZADA", "ANULADA"]
    medio_pago: str
    reserva_id: str | None = None

    @field_serializer("total")
    def _total_como_texto(self, total: Decimal) -> str:
        return f"{total:.2f}"


class Evento(BaseModel):
    tipo: str
    registrado_en: str


def _ahora() -> str:
    return datetime.now(UTC).isoformat()


def crear_app(config: Configuracion | None = None, **opciones: Any) -> FastAPI:
    config = config or Configuracion()
    app = crear_base("ms-pagos", "Pagos", config, **opciones)
    catalogo = Dependencia("ms-catalogo", config.url_catalogo)
    inventario = Dependencia("ms-inventario", config.url_inventario)
    tokens = TokenDeServicio(config.url_token, config.cliente_id, config.cliente_secreto)
    autorizaciones: dict[str, dict[str, Any]] = {}
    eventos: dict[str, list[dict[str, str]]] = {}
    por_clave: dict[str, str] = {}  # Idempotency-Key -> autorizacion_id

    async def precio_de(sku: str) -> Decimal:
        respuesta = await llamar(app.state.http, catalogo, "GET", f"/productos/{segmento(sku)}")
        if respuesta.status_code == 404:
            raise ErrorHttp(404, f"No existe el producto con SKU {sku}")
        if respuesta.status_code != 200:
            raise ErrorHttp(502, "ms-catalogo respondio mal")
        return Decimal(str(respuesta.json()["precio"]))

    async def disponible_de(sku: str) -> int:
        token = await tokens.obtener(app.state.http)
        respuesta = await llamar(app.state.http, inventario, "GET", f"/existencias/{segmento(sku)}", token=token)
        if respuesta.status_code == 404:
            raise ErrorHttp(404, f"No existe existencia para el SKU {sku}")
        if respuesta.status_code != 200:
            raise ErrorHttp(502, "ms-inventario respondio mal")
        return int(respuesta.json()["disponible"])

    def buscar(autorizacion_id: str) -> dict[str, Any]:
        if autorizacion_id not in autorizaciones:
            raise ErrorHttp(404, f"No existe la autorizacion {autorizacion_id}")
        return autorizaciones[autorizacion_id]

    @app.post(
        "/api/v1/autorizaciones",
        status_code=201,
        response_model=AutorizacionRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(402, 404, 409, 502, 504)},
        tags=["autorizaciones"],
    )
    async def autorizar(
        entrada: AutorizacionCrear,
        _usuario: Annotated[Usuario, requiere("pagos:autorizar")],
        clave: ClaveIdempotencia = None,
    ) -> dict[str, Any]:
        # Misma clave → misma respuesta, sin volver a cobrar (CONVENCIONES §7)
        if clave is not None and clave in por_clave:
            return autorizaciones[por_clave[clave]]
        if entrada.reserva_id is None:
            # Precio y disponible a la vez: la latencia es la de la llamada más lenta, no la suma
            precio, disponible = await asyncio.gather(precio_de(entrada.sku), disponible_de(entrada.sku))
            if entrada.unidades > disponible:
                raise ErrorHttp(
                    409,
                    f"Stock insuficiente para {entrada.sku}",
                    extra={"sku": entrada.sku, "solicitado": entrada.unidades, "disponible": disponible},
                )
        else:
            precio = await precio_de(entrada.sku)
        total = (precio * entrada.unidades).quantize(Decimal("0.01"))
        if total > config.monto_maximo:
            raise ErrorHttp(402, "Pago rechazado", extra={"estado": "RECHAZADA"})
        autorizacion: dict[str, Any] = {
            "autorizacion_id": str(uuid.uuid4()),
            "sku": entrada.sku,
            "unidades": entrada.unidades,
            "total": total,
            "estado": "AUTORIZADA",
            "medio_pago": entrada.medio_pago,
            "reserva_id": entrada.reserva_id,
        }
        autorizaciones[autorizacion["autorizacion_id"]] = autorizacion
        eventos[autorizacion["autorizacion_id"]] = [{"tipo": "AUTORIZADA", "registrado_en": _ahora()}]
        if clave is not None:
            por_clave[clave] = autorizacion["autorizacion_id"]
        return autorizacion

    @app.get(
        "/api/v1/autorizaciones",
        response_model=list[AutorizacionRespuesta],
        responses=ERRORES_SEGURIDAD,
        tags=["autorizaciones"],
    )
    async def listar(
        _usuario: Annotated[Usuario, requiere("pagos:leer")],
        response: Response,
        limite: Annotated[int, Query(ge=1, le=100)] = 20,
        desplazamiento: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    ) -> list[dict[str, Any]]:
        todas = list(autorizaciones.values())
        response.headers["X-Total-Count"] = str(len(todas))
        return todas[desplazamiento : desplazamiento + limite]

    @app.get(
        "/api/v1/autorizaciones/{autorizacion_id}",
        response_model=AutorizacionRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["autorizaciones"],
    )
    async def obtener(autorizacion_id: IdRuta, _usuario: Annotated[Usuario, requiere("pagos:leer")]) -> dict[str, Any]:
        return buscar(autorizacion_id)

    @app.put(
        "/api/v1/autorizaciones/{autorizacion_id}/anulacion",
        response_model=AutorizacionRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["autorizaciones"],
    )
    async def anular(autorizacion_id: IdRuta, _usuario: Annotated[Usuario, requiere("pagos:anular")]) -> dict[str, Any]:
        autorizacion = buscar(autorizacion_id)
        if autorizacion["estado"] != "ANULADA":  # anular dos veces deja lo mismo (idempotente)
            autorizacion["estado"] = "ANULADA"
            eventos[autorizacion_id].append({"tipo": "ANULADA", "registrado_en": _ahora()})
        return autorizacion

    @app.get(
        "/api/v1/autorizaciones/{autorizacion_id}/eventos",
        response_model=list[Evento],
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["autorizaciones"],
    )
    async def historial(
        autorizacion_id: IdRuta, _usuario: Annotated[Usuario, requiere("pagos:leer")]
    ) -> list[dict[str, str]]:
        buscar(autorizacion_id)
        return eventos[autorizacion_id]

    return app
