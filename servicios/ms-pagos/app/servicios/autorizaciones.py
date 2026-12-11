"""Caso de uso: autorizar, consultar y anular pagos.

Esta capa no conoce HTTP: recibe datos simples, lanza excepciones de dominio
y depende de interfaces (``Protocol``), no de clases concretas. Por eso se
prueba con pytest sin levantar servidor.
"""

import asyncio
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Protocol, cast
from uuid import uuid4

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

from app import metricas
from app.dominio import Autorizacion, EstadoAutorizacion, Evento
from app.errores import (
    AutorizacionNoEncontrada,
    LimiteFueraDeRango,
    PagoRechazado,
    ProductoNoEncontrado,
    SolicitudEnCurso,
    StockInsuficiente,
)
from app.repositorios.base import AlmacenIdempotencia, RepositorioAutorizaciones

tracer = trace.get_tracer("mercadoandino.pagos")


def clasificar(exc: BaseException) -> str:
    """Traduce una excepción al atributo «resultado» (conjunto pequeño y fijo)."""
    if isinstance(exc, PagoRechazado):
        return "rechazada"
    if isinstance(exc, StockInsuficiente):
        return "sin_stock"
    if isinstance(exc, ProductoNoEncontrado):
        return "no_encontrado"
    if isinstance(exc, SolicitudEnCurso):
        return "en_curso"
    return "error_dependencia"


DOS_DECIMALES = Decimal("0.01")


class FuentePrecios(Protocol):
    async def precio(self, sku: str) -> Decimal: ...


class FuenteDisponible(Protocol):
    async def disponible(self, sku: str) -> int: ...


# Tiempo tras el cual una reserva sin autorización se considera huérfana.
RESERVA_VENCE = timedelta(seconds=30)


@dataclass(frozen=True)
class SolicitudAutorizacion:
    sku: str
    unidades: int
    medio_pago: str
    reserva_id: str | None = None


@dataclass(frozen=True)
class ResultadoAutorizacion:
    autorizacion: Autorizacion
    repetida: bool  # True si vino de la clave de idempotencia (no se repitió el efecto)


class ServicioAutorizaciones:
    def __init__(
        self,
        catalogo: FuentePrecios,
        inventario: FuenteDisponible,
        repositorio: RepositorioAutorizaciones,
        idempotencia: AlmacenIdempotencia,
        monto_maximo: Decimal,
        pagina_tamano_maximo: int = 100,
    ) -> None:
        self._catalogo = catalogo
        self._inventario = inventario
        self._repo = repositorio
        self._idem = idempotencia
        self._monto_maximo = monto_maximo
        self._pagina_maxima = pagina_tamano_maximo

    async def autorizar(
        self,
        solicitud: SolicitudAutorizacion,
        clave_idempotencia: str | None = None,
        sub: str = "anonimo",
    ) -> ResultadoAutorizacion:
        """Autoriza un pago, observado con un tramo manual y las tres métricas.

        El nombre del tramo es fijo (``pagos.autorizar``, baja cardinalidad); los
        valores concretos van como atributos. Las llamadas a catálogo e inventario
        aparecen como tramos hijos gracias a la instrumentación de httpx.
        """
        inicio = time.perf_counter()
        en_curso = metricas.autorizaciones_en_curso()
        en_curso.add(1)
        resultado = "autorizada"
        with tracer.start_as_current_span("pagos.autorizar") as tramo:
            tramo.set_attribute("pago.medio_pago", solicitud.medio_pago)
            tramo.set_attribute("pago.unidades", solicitud.unidades)
            tramo.set_attribute("pago.con_reserva", solicitud.reserva_id is not None)
            tramo.set_attribute("pago.idempotente", clave_idempotencia is not None)
            try:
                respuesta = await self._autorizar_idempotente(solicitud, clave_idempotencia, sub)
                resultado = "repetida" if respuesta.repetida else "autorizada"
                return respuesta
            except Exception as exc:
                resultado = clasificar(exc)
                if resultado == "error_dependencia":  # solo las fallas técnicas marcan error
                    tramo.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                raise
            finally:
                tramo.set_attribute("pago.resultado", resultado)
                atributos = {"resultado": resultado}
                metricas.autorizaciones_total().add(1, atributos)
                metricas.autorizacion_duracion().record(time.perf_counter() - inicio, atributos)
                en_curso.add(-1)

    async def _autorizar_idempotente(
        self,
        solicitud: SolicitudAutorizacion,
        clave_idempotencia: str | None,
        sub: str,
    ) -> ResultadoAutorizacion:
        if clave_idempotencia is None:
            return ResultadoAutorizacion(await self._autorizar(solicitud, sub), repetida=False)

        # 1) El candado evita la carrera entre peticiones del mismo proceso.
        # 2) La clave se RESERVA en la base antes de cobrar: si dos réplicas reciben
        #    el mismo reintento, solo una gana el INSERT; la otra devuelve el pago
        #    ya hecho o 409 «en curso». Así un rollout nunca duplica un cobro.
        async with self._idem.bloqueo(clave_idempotencia):
            nuevo_id = str(uuid4())
            duenio, reservada_en = await self._idem.reservar(clave_idempotencia, nuevo_id)
            if duenio != nuevo_id:
                previa = await self._repo.obtener(duenio)
                if previa is not None:
                    return ResultadoAutorizacion(previa, repetida=True)
                if datetime.now(UTC) - reservada_en < RESERVA_VENCE:
                    raise SolicitudEnCurso()
                # Reserva huérfana (el pod que la tomó murió antes de terminar):
                # se libera y se toma de nuevo.
                await self._idem.liberar(clave_idempotencia)
                duenio, _ = await self._idem.reservar(clave_idempotencia, nuevo_id)
                if duenio != nuevo_id:  # pragma: no cover - otra réplica ganó la nueva reserva
                    raise SolicitudEnCurso()

            try:
                autorizacion = await self._autorizar(solicitud, sub, nuevo_id)
            except BaseException:
                # Un 402, 409 o 503 no deja la clave tomada: el cliente puede reintentar.
                await self._idem.liberar(clave_idempotencia)
                raise
            return ResultadoAutorizacion(autorizacion, repetida=False)

    async def _autorizar(
        self, solicitud: SolicitudAutorizacion, sub: str, autorizacion_id: str | None = None
    ) -> Autorizacion:
        precio, disponible = await self._consultar_dependencias(solicitud)

        # Regla 1: no se autoriza lo que no hay (solo si nadie reservó antes).
        if disponible is not None and disponible < solicitud.unidades:
            raise StockInsuficiente(solicitud.sku, solicitud.unidades, disponible)

        # Regla 2: total con Decimal y 2 decimales.
        total = (precio * solicitud.unidades).quantize(DOS_DECIMALES, rounding=ROUND_HALF_UP)

        # Regla 3: tope de monto configurable.
        if total > self._monto_maximo:
            raise PagoRechazado()

        autorizacion = Autorizacion(
            sku=solicitud.sku,
            unidades=solicitud.unidades,
            total=total,
            medio_pago=solicitud.medio_pago,
            reserva_id=solicitud.reserva_id,
        )
        if autorizacion_id is not None:
            autorizacion.autorizacion_id = autorizacion_id
        await self._repo.guardar(autorizacion)
        # Auditoría: quién autorizó y cuándo (autorizada_por).
        await self._repo.agregar_evento(
            Evento(autorizacion.autorizacion_id, EstadoAutorizacion.AUTORIZADA, sub)
        )
        return autorizacion

    async def _consultar_dependencias(
        self, solicitud: SolicitudAutorizacion
    ) -> tuple[Decimal, int | None]:
        """Precio y disponible en paralelo: la latencia es la de la más lenta, no la suma.

        Con ``reserva_id``, ms-pedidos ya reservó: solo se consulta el precio.
        """
        if solicitud.reserva_id is not None:
            return await self._catalogo.precio(solicitud.sku), None

        resultados = await asyncio.gather(
            self._catalogo.precio(solicitud.sku),
            self._inventario.disponible(solicitud.sku),
            return_exceptions=True,
        )
        # Si ambas fallan, se informa primero la de catálogo (orden determinista).
        for resultado in resultados:
            if isinstance(resultado, BaseException):
                raise resultado
        precio, disponible = resultados
        return cast(Decimal, precio), cast(int, disponible)

    async def obtener(self, autorizacion_id: str) -> Autorizacion:
        autorizacion = await self._repo.obtener(autorizacion_id)
        if autorizacion is None:
            raise AutorizacionNoEncontrada(autorizacion_id)
        return autorizacion

    async def listar(
        self,
        estado: EstadoAutorizacion | None = None,
        sku: str | None = None,
        limite: int = 20,
        desplazamiento: int = 0,
    ) -> tuple[list[Autorizacion], int]:
        if not 1 <= limite <= self._pagina_maxima:
            raise LimiteFueraDeRango(limite, self._pagina_maxima)
        return await self._repo.listar(estado, sku, limite, desplazamiento)

    async def eventos(self, autorizacion_id: str) -> list[Evento]:
        await self.obtener(autorizacion_id)  # 404 si no existe
        return await self._repo.eventos(autorizacion_id)

    async def anular(self, autorizacion_id: str, sub: str = "anonimo") -> Autorizacion:
        """Un pago no se borra: se anula y queda constancia de quién y cuándo.

        Idempotente: anular dos veces devuelve el mismo estado y un solo evento.
        """
        autorizacion = await self.obtener(autorizacion_id)
        if autorizacion.anular():
            await self._repo.guardar(autorizacion)
            await self._repo.agregar_evento(
                Evento(autorizacion_id, EstadoAutorizacion.ANULADA, sub)  # anulada_por
            )
        return autorizacion
