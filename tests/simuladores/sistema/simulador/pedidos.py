"""Simulador de ms-pedidos (A04, puerto 8003): orquesta la compra con una saga.

    T1  catálogo: precio del producto  ┐ en paralelo (gather con return_exceptions)
    T1' inventario: reservar unidades  ┘
    T2  pagos: autorizar (con reserva_id)
    T3  PedidoConfirmado (registro JSON)

Compensaciones (nunca queda una reserva huérfana a propósito):
    T1' bien y T1 falla      → liberar la reserva → 404/502/503/504
    T2 rechazado (402)       → liberar la reserva → pedido ANULADO, 402
    T2 con pagos caído       → liberar la reserva → 503/504
    T1' falla con 409        → nada que compensar → 409 con el disponible real

Cada dependencia tiene su cortacircuitos: con ms-inventario en 0 réplicas, tras unos fallos el
circuito se abre y pedidos responde 503 en milisegundos (verificación 10 del clúster).
"""

import asyncio
import time
import uuid
from collections.abc import Callable
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Header, Path, Query, Response
from pydantic import BaseModel, Field, StringConstraints, field_serializer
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
    registrar,
    requiere,
    segmento,
)

Estado = Literal["CONFIRMADO", "ANULADO", "CANCELADO"]


class Configuracion(ConfiguracionComun):
    model_config = SettingsConfigDict(env_prefix="PEDIDOS_", extra="ignore")
    url_catalogo: str = "http://ms-catalogo/api/v1"
    url_inventario: str = "http://ms-inventario/api/v1"
    url_pagos: str = "http://ms-pagos/api/v1"
    url_token: str = "http://keycloak:8090/realms/mercadoandino/protocol/openid-connect/token"
    cliente_id: str = "ms-pedidos"
    cliente_secreto: str = ""  # del Secret ms-pedidos-secret
    breaker_fallos: int = Field(default=5, ge=1, le=100)
    breaker_reset_segundos: float = Field(default=10.0, gt=0, le=600)
    # Si tras reservar quedan menos unidades que esto, queda un aviso de stock bajo en el registro
    umbral_stock_bajo: int = Field(default=5, ge=0, le=1000)


IdRuta = Annotated[str, Path(min_length=1, max_length=64)]
ClaveIdempotencia = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


class PedidoCrear(BaseModel):
    sku: Annotated[str, StringConstraints(min_length=3, max_length=20), Strict()]
    unidades: Annotated[int, Field(ge=1, le=1000), Strict()]
    medio_pago: Literal["tarjeta", "pse", "efectivo"]


class PedidoModificar(BaseModel):
    nota_entrega: Annotated[str, StringConstraints(min_length=1, max_length=200), Strict()]


class PedidoRespuesta(BaseModel):
    pedido_id: str
    sku: str
    unidades: int
    total: Decimal
    estado: Estado
    reserva_id: str | None
    autorizacion_id: str | None
    nota_entrega: str | None = None

    @field_serializer("total")
    def _total_como_texto(self, total: Decimal) -> str:
        return f"{total:.2f}"


class ReplicaInventario(BaseModel):
    instancia: str
    puerto: int


def crear_app(
    config: Configuracion | None = None, reloj: Callable[[], float] = time.monotonic, **opciones: Any
) -> FastAPI:
    config = config or Configuracion()

    def circuito() -> Circuito:
        # `reloj` lo cambian las pruebas para "adelantar el tiempo" sin dormir
        return Circuito(config.breaker_fallos, config.breaker_reset_segundos, reloj)

    catalogo = Dependencia("ms-catalogo", config.url_catalogo, circuito())
    inventario = Dependencia("ms-inventario", config.url_inventario, circuito())
    pagos = Dependencia("ms-pagos", config.url_pagos, circuito())

    def estado_circuitos() -> dict[str, Any]:
        # /diagnostico muestra cada circuito: el script E2E lo usa para comprobar que se abrió
        return {"circuitos": {d.nombre: d.circuito.estado for d in (catalogo, inventario, pagos) if d.circuito}}

    app = crear_base("ms-pedidos", "Pedidos", config, diagnostico_extra=estado_circuitos, **opciones)
    tokens = TokenDeServicio(config.url_token, config.cliente_id, config.cliente_secreto)
    pedidos: dict[str, dict[str, Any]] = {}
    por_clave: dict[str, str] = {}

    async def precio_de(sku: str) -> Decimal:
        respuesta = await llamar(app.state.http, catalogo, "GET", f"/productos/{segmento(sku)}")
        if respuesta.status_code == 404:
            raise ErrorHttp(404, f"No existe el producto con SKU {sku}")
        if respuesta.status_code != 200:
            raise ErrorHttp(502, "ms-catalogo respondio mal")
        return Decimal(str(respuesta.json()["precio"]))

    async def reservar(sku: str, unidades: int, token: str) -> str:
        respuesta = await llamar(
            app.state.http,
            inventario,
            "POST",
            f"/existencias/{segmento(sku)}/reservas",
            token=token,
            json={"unidades": unidades},
        )
        if respuesta.status_code == 201:
            try:
                cuerpo = respuesta.json()
                reserva_id, quedan = str(cuerpo["reserva_id"]), int(cuerpo["disponible"])
            except (ValueError, KeyError, TypeError):
                # Un 201 sin lo acordado (p. ej. `stock` en vez de `disponible`): 502 y no un 500.
                # Es justo lo que el contrato Pact de tests/contrato frena ANTES de desplegar.
                registrar("RespuestaFueraDeContrato", dependencia="ms-inventario", sku=sku)
                raise ErrorHttp(502, "ms-inventario respondio mal") from None
            if quedan < config.umbral_stock_bajo:
                registrar("StockBajo", sku=sku, disponible=quedan)  # aviso para reponer
            return reserva_id
        if respuesta.status_code == 409:
            # El 409 es del negocio y se propaga con las unidades reales que dio inventario
            cuerpo = respuesta.json()
            raise ErrorHttp(
                409,
                cuerpo.get("detail", f"Stock insuficiente para {sku}"),
                extra={k: v for k, v in cuerpo.items() if k != "detail"},
            )
        if respuesta.status_code == 404:
            raise ErrorHttp(404, f"No existe existencia para el SKU {sku}")
        raise ErrorHttp(502, "ms-inventario respondio mal")

    async def liberar(sku: str, reserva_id: str, token: str) -> None:
        """Compensación: si falla no se esconde, queda en el registro como reserva huérfana."""
        try:
            respuesta = await llamar(
                app.state.http,
                inventario,
                "DELETE",
                f"/existencias/{segmento(sku)}/reservas/{segmento(reserva_id)}",
                token=token,
            )
            liberada = respuesta.status_code == 204
        except ErrorHttp:
            liberada = False
        if not liberada:
            registrar("ReservaHuerfana", sku=sku, reserva_id=reserva_id)

    async def autorizar_pago(entrada: PedidoCrear, reserva_id: str, token: str, clave: str) -> str:
        respuesta = await llamar(
            app.state.http,
            pagos,
            "POST",
            "/autorizaciones",
            token=token,
            cabeceras={"Idempotency-Key": clave},
            json={
                "sku": entrada.sku,
                "unidades": entrada.unidades,
                "medio_pago": entrada.medio_pago,
                "reserva_id": reserva_id,
            },
        )
        if respuesta.status_code == 201:
            return str(respuesta.json()["autorizacion_id"])
        if respuesta.status_code in (402, 404, 409):
            cuerpo = respuesta.json()
            raise ErrorHttp(
                respuesta.status_code,
                cuerpo.get("detail", "Pago rechazado"),
                extra={k: v for k, v in cuerpo.items() if k != "detail"},
            )
        raise ErrorHttp(502, "ms-pagos respondio mal")

    async def anular_pago(autorizacion_id: str, token: str) -> None:
        try:
            await llamar(
                app.state.http, pagos, "PUT", f"/autorizaciones/{segmento(autorizacion_id)}/anulacion", token=token
            )
        except ErrorHttp:
            registrar("AnulacionPendiente", autorizacion_id=autorizacion_id)

    def buscar(pedido_id: str) -> dict[str, Any]:
        if pedido_id not in pedidos:
            raise ErrorHttp(404, f"No existe el pedido {pedido_id}")
        return pedidos[pedido_id]

    @app.post(
        "/api/v1/pedidos",
        status_code=201,
        response_model=PedidoRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(402, 404, 409, 502, 504)},
        tags=["pedidos"],
    )
    async def crear(
        entrada: PedidoCrear,
        _usuario: Annotated[Usuario, requiere("pedidos:crear")],
        clave: ClaveIdempotencia = None,
    ) -> dict[str, Any]:
        if clave is not None and clave in por_clave:
            return pedidos[por_clave[clave]]  # reintento: mismo pedido, sin reservar ni cobrar otra vez
        pedido_id = str(uuid.uuid4())
        token = await tokens.obtener(app.state.http)  # token de pedidos, no el de ana.cliente

        # T1 y T1' en paralelo. return_exceptions=True: si una falla, igual sabemos si la otra
        # alcanzó a reservar (y entonces hay que compensar).
        precio, reserva = await asyncio.gather(
            precio_de(entrada.sku), reservar(entrada.sku, entrada.unidades, token), return_exceptions=True
        )
        if isinstance(reserva, BaseException):
            # Sin reserva no hay nada que compensar. Si el SKU ni existe en catálogo, ese es el error real.
            if isinstance(precio, ErrorHttp) and precio.estado == 404:
                raise precio
            raise reserva
        if isinstance(precio, BaseException):
            await liberar(entrada.sku, reserva, token)  # compensación 1
            raise precio

        total = (precio * entrada.unidades).quantize(Decimal("0.01"))
        try:
            autorizacion_id = await autorizar_pago(entrada, reserva, token, f"{clave or pedido_id}:pago")
        except ErrorHttp as exc:
            await liberar(entrada.sku, reserva, token)  # compensaciones 2 y 3
            if exc.estado == 402:
                pedidos[pedido_id] = {
                    "pedido_id": pedido_id,
                    "sku": entrada.sku,
                    "unidades": entrada.unidades,
                    "total": total,
                    "estado": "ANULADO",
                    "reserva_id": None,
                    "autorizacion_id": None,
                }
                exc.cuerpo["pedido_id"] = pedido_id
            registrar("PedidoAnulado", pedido_id=pedido_id, motivo=exc.cuerpo["detail"])
            raise

        pedido = {
            "pedido_id": pedido_id,
            "sku": entrada.sku,
            "unidades": entrada.unidades,
            "total": total,
            "estado": "CONFIRMADO",
            "reserva_id": reserva,
            "autorizacion_id": autorizacion_id,
        }
        pedidos[pedido_id] = pedido
        if clave is not None:
            por_clave[clave] = pedido_id
        registrar("PedidoConfirmado", pedido_id=pedido_id, sku=entrada.sku, total=str(total))
        return pedido

    @app.get("/api/v1/pedidos", response_model=list[PedidoRespuesta], responses=ERRORES_SEGURIDAD, tags=["pedidos"])
    async def listar(
        _usuario: Annotated[Usuario, requiere("pedidos:leer")],
        response: Response,
        estado: Estado | None = None,
        limite: Annotated[int, Query(ge=1, le=100)] = 20,
        desplazamiento: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
    ) -> list[dict[str, Any]]:
        filas = [p for p in pedidos.values() if estado in (None, p["estado"])]
        response.headers["X-Total-Count"] = str(len(filas))
        return filas[desplazamiento : desplazamiento + limite]

    @app.get(
        "/api/v1/pedidos/{pedido_id}",
        response_model=PedidoRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["pedidos"],
    )
    async def obtener(pedido_id: IdRuta, _usuario: Annotated[Usuario, requiere("pedidos:leer")]) -> dict[str, Any]:
        return buscar(pedido_id)

    @app.patch(
        "/api/v1/pedidos/{pedido_id}",
        response_model=PedidoRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404, 409)},
        tags=["pedidos"],
    )
    async def modificar(
        pedido_id: IdRuta, entrada: PedidoModificar, _usuario: Annotated[Usuario, requiere("pedidos:crear")]
    ) -> dict[str, Any]:
        pedido = buscar(pedido_id)
        if pedido["estado"] != "CONFIRMADO":
            raise ErrorHttp(409, f"El pedido {pedido_id} esta {pedido['estado']} y ya no se modifica")
        pedido["nota_entrega"] = entrada.nota_entrega
        return pedido

    async def cancelar_pedido(pedido: dict[str, Any]) -> dict[str, Any]:
        if pedido["estado"] == "CONFIRMADO":
            token = await tokens.obtener(app.state.http)
            await liberar(pedido["sku"], pedido["reserva_id"], token)
            await anular_pago(pedido["autorizacion_id"], token)
            pedido["estado"] = "CANCELADO"
            registrar("PedidoCancelado", pedido_id=pedido["pedido_id"])
        return pedido  # cancelar dos veces deja lo mismo (idempotente)

    @app.put(
        "/api/v1/pedidos/{pedido_id}/cancelacion",
        response_model=PedidoRespuesta,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["pedidos"],
    )
    async def cancelar(pedido_id: IdRuta, _usuario: Annotated[Usuario, requiere("pedidos:cancelar")]) -> dict[str, Any]:
        return await cancelar_pedido(buscar(pedido_id))

    @app.delete(
        "/api/v1/pedidos/{pedido_id}",
        status_code=204,
        responses={**ERRORES_SEGURIDAD, **errores(404)},
        tags=["pedidos"],
    )
    async def eliminar(pedido_id: IdRuta, _usuario: Annotated[Usuario, requiere("pedidos:cancelar")]) -> None:
        await cancelar_pedido(buscar(pedido_id))  # primero se compensa; luego se olvida
        pedidos.pop(pedido_id, None)

    # Pregunta a inventario qué réplica atendió: con el Service de Kubernetes se ve el reparto
    @app.get(
        "/api/v1/diagnostico/inventario",
        response_model=ReplicaInventario,
        responses=errores(502, 503, 504),
        tags=["salud"],
    )
    async def replica_inventario() -> dict[str, Any]:
        respuesta = await llamar(app.state.http, inventario, "GET", "/diagnostico")
        if respuesta.status_code != 200:
            raise ErrorHttp(502, "ms-inventario respondio mal")
        return dict(respuesta.json())

    return app
