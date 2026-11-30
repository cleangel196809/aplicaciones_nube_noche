import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timezone

import httpx
import pybreaker
import structlog
from opentelemetry import metrics, trace
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential, wait_random

from app.errores import ConflictoEstadoPedido, DependenciaNoDisponible, ErrorNegocioDependencia
from app.esquemas import PedidoActualizar, PedidoEntrada, PedidoSalida
from app.estados import transicionar
from app.repositorio import RepositorioPedidos

log = structlog.get_logger()
tracer = trace.get_tracer("ms-pedidos")
meter = metrics.get_meter("mercadoandino.pedidos")

pedidos_creados_total = meter.create_counter("pedidos_creados_total", description="Pedidos creados por resultado")
pedidos_saga_duracion_segundos = meter.create_histogram(
    "pedidos_saga_duracion_segundos",
    unit="s",
    description="Duracion de sagas en ms-pedidos",
)
pedidos_en_curso = meter.create_up_down_counter("pedidos_en_curso", description="Pedidos o sagas en curso")

ERRORES_RED = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.RemoteProtocolError)


def _es_falla_servidor(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


def crear_breaker(nombre: str, fallos: int = 5, reset_segundos: float = 30.0) -> pybreaker.CircuitBreaker:
    return pybreaker.CircuitBreaker(
        fail_max=fallos,
        reset_timeout=reset_segundos,
        name=nombre,
        exclude=[lambda e: not _es_falla_servidor(e)],
    )


class OrquestadorPedidos:
    def __init__(
        self,
        repo: RepositorioPedidos,
        cliente: httpx.AsyncClient,
        *,
        url_catalogo: str,
        url_inventario: str,
        url_pagos: str,
        reintentos_max: int = 3,
        breaker_pagos: pybreaker.CircuitBreaker | None = None,
        breaker_inventario: pybreaker.CircuitBreaker | None = None,
        breaker_catalogo: pybreaker.CircuitBreaker | None = None,
    ) -> None:
        self._repo = repo
        self._cliente = cliente
        self._url_catalogo = url_catalogo.rstrip("/")
        self._url_inventario = url_inventario.rstrip("/")
        self._url_pagos = url_pagos.rstrip("/")
        self._reintentos_max = reintentos_max
        self._breaker_pagos = breaker_pagos or crear_breaker("ms-pagos")
        self._breaker_inventario = breaker_inventario or crear_breaker("ms-inventario")
        self._breaker_catalogo = breaker_catalogo or crear_breaker("ms-catalogo")

    async def _invocar(
        self,
        servicio: str,
        breaker: pybreaker.CircuitBreaker,
        llamada: Callable[[], Awaitable[httpx.Response]],
        *,
        idempotente: bool,
    ) -> httpx.Response:
        reintentos = AsyncRetrying(
            stop=stop_after_attempt(self._reintentos_max if idempotente else 1),
            wait=wait_exponential(multiplier=0.2, max=1.0) + wait_random(0, 0.2),
            retry=retry_if_exception_type(ERRORES_RED),
            reraise=True,
        )

        async def _intentar() -> httpx.Response:
            async for intento in reintentos:
                with intento:
                    resp = await llamada()
                    if resp.status_code >= 500:
                        resp.raise_for_status()
                    return resp
            raise AssertionError("inalcanzable")

        try:
            with breaker.calling():
                resp = await _intentar()
        except pybreaker.CircuitBreakerError as exc:
            raise DependenciaNoDisponible(servicio, circuito_abierto=True, reintentar_en=1) from exc
        except ERRORES_RED as exc:
            raise DependenciaNoDisponible(servicio, circuito_abierto=False, reintentar_en=5) from exc

        if resp.status_code >= 400:
            raise ErrorNegocioDependencia(resp.status_code, resp.text or f"Error en {servicio}")
        return resp

    async def crear_pedido(
        self,
        datos: PedidoEntrada,
        *,
        idempotency_key: str,
        autorizacion: str | None,
        sujeto: str,
        request_id: str,
    ) -> PedidoSalida:
        existente = self._repo.buscar_por_clave(idempotency_key)
        if existente:
            return self._repo.obtener(existente)

        inicio = time.perf_counter()
        pedidos_en_curso.add(1)
        headers = {"X-Request-Id": request_id, "Idempotency-Key": idempotency_key}
        if autorizacion:
            headers["Authorization"] = autorizacion

        total = sum(i.cantidad * i.precio_unitario for i in datos.items)
        with tracer.start_as_current_span("pedidos.saga") as span:
            span.set_attribute("pedido.operacion", "crear")
            try:
                for item in datos.items:
                    with tracer.start_as_current_span("pedidos.paso.catalogo"):
                        await self._invocar(
                            "ms-catalogo",
                            self._breaker_catalogo,
                            lambda sku=item.sku: self._cliente.get(f"{self._url_catalogo}/api/v1/productos/{sku}", headers=headers),
                            idempotente=True,
                        )
                    with tracer.start_as_current_span("pedidos.paso.inventario"):
                        await self._invocar(
                            "ms-inventario",
                            self._breaker_inventario,
                            lambda sku=item.sku, cant=item.cantidad: self._cliente.post(
                                f"{self._url_inventario}/api/v1/existencias/{sku}/reservas",
                                json={"cantidad": cant},
                                headers=headers,
                            ),
                            idempotente=True,
                        )

                with tracer.start_as_current_span("pedidos.paso.pagos"):
                    await self._invocar(
                        "ms-pagos",
                        self._breaker_pagos,
                        lambda: self._cliente.post(
                            f"{self._url_pagos}/api/v1/autorizaciones",
                            json={"cliente_id": datos.cliente_id, "total": total},
                            headers=headers,
                        ),
                        idempotente=True,
                    )

                pedido = PedidoSalida(
                    id=str(uuid.uuid4()),
                    cliente_id=datos.cliente_id,
                    items=datos.items,
                    total=total,
                    estado="CONFIRMADO",
                    nota=datos.nota,
                    creado_por=sujeto,
                    creado_en=datetime.now(timezone.utc),
                )
                creado = self._repo.crear(pedido)
                self._repo.registrar_clave(idempotency_key, creado.id)
                pedidos_creados_total.add(1, {"resultado": "confirmado"})
                log.info("pedido_creado", pedido_id=creado.id, creado_por=sujeto)
                return creado
            except Exception:
                pedidos_creados_total.add(1, {"resultado": "error"})
                raise
            finally:
                pedidos_en_curso.add(-1)
                pedidos_saga_duracion_segundos.record(time.perf_counter() - inicio)

    async def cancelar_pedido(
        self,
        pedido_id: str,
        *,
        autorizacion: str | None,
        sujeto: str,
        request_id: str,
    ) -> PedidoSalida:
        pedido = self._repo.obtener(pedido_id)
        if pedido.estado == "CANCELADO":
            return pedido
        if pedido.estado == "ANULADO":
            raise ConflictoEstadoPedido("No se puede cancelar un pedido en estado ANULADO")
        transicionar(pedido.estado, "CANCELADO")

        inicio = time.perf_counter()
        pedidos_en_curso.add(1)
        headers = {"X-Request-Id": request_id}
        if autorizacion:
            headers["Authorization"] = autorizacion

        with tracer.start_as_current_span("pedidos.saga") as span:
            span.set_attribute("pedido.operacion", "cancelar")
            span.set_attribute("pedido.id", pedido_id)
            try:
                with tracer.start_as_current_span("pedidos.compensar.pagos"):
                    await self._invocar(
                        "ms-pagos",
                        self._breaker_pagos,
                        lambda: self._cliente.put(f"{self._url_pagos}/api/v1/autorizaciones/{pedido_id}/anulacion", headers=headers),
                        idempotente=True,
                    )

                try:
                    with tracer.start_as_current_span("pedidos.compensar.inventario"):
                        for item in pedido.items:
                            await self._invocar(
                                "ms-inventario",
                                self._breaker_inventario,
                                lambda sku=item.sku: self._cliente.delete(
                                    f"{self._url_inventario}/api/v1/existencias/{sku}/reservas/{pedido_id}",
                                    headers=headers,
                                ),
                                idempotente=True,
                            )
                except Exception as exc:
                    actualizado = self._repo.cambiar_estado(
                        pedido_id,
                        "CANCELADO",
                        cancelado_por=sujeto,
                        compensacion_pendiente=True,
                    )
                    log.error("compensacion_pendiente", pedido_id=pedido_id, cancelado_por=sujeto, error=str(exc))
                    return actualizado

                actualizado = self._repo.cambiar_estado(
                    pedido_id,
                    "CANCELADO",
                    cancelado_por=sujeto,
                    compensacion_pendiente=False,
                )
                log.info("pedido_cancelado", pedido_id=pedido_id, cancelado_por=sujeto)
                return actualizado
            finally:
                pedidos_en_curso.add(-1)
                pedidos_saga_duracion_segundos.record(time.perf_counter() - inicio)

    def listar(self, estado: str | None, limite: int, desplazamiento: int) -> tuple[list[PedidoSalida], int]:
        return self._repo.listar(estado, limite, desplazamiento)

    def obtener(self, pedido_id: str) -> PedidoSalida:
        return self._repo.obtener(pedido_id)

    def actualizar_nota(self, pedido_id: str, datos: PedidoActualizar) -> PedidoSalida:
        return self._repo.actualizar_nota(pedido_id, datos.nota)

    def eliminar(self, pedido_id: str) -> None:
        self._repo.eliminar(pedido_id)
