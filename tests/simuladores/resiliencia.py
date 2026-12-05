"""Patrones de resiliencia de la semana 5 (reintento con jitter, cortocircuito y mamparo).

Es el patrón de REFERENCIA del kit del Parcial 2: ms-pagos, ms-pedidos y bff-web lo copian a su
servicio. Las pruebas de tests/resiliencia/test_patrones.py lo ejercitan con fallas simuladas
(httpx.MockTransport) para comprobar el comportamiento sin esperar tiempos reales.
"""
import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

import httpx
import pybreaker
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential, wait_random

T = TypeVar("T")

# Solo los errores de RED son reintentables. Un 404, 409 o 402 es una respuesta del negocio
ERRORES_DE_RED = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.RemoteProtocolError)


class DependenciaNoDisponible(Exception):
    """Circuito abierto o dependencia caída. Lleva el NOMBRE del servicio (503 en la API)."""

    def __init__(self, servicio: str, circuito_abierto: bool = False) -> None:
        super().__init__(f"{servicio} no disponible" + (" (circuito abierto)" if circuito_abierto else ""))
        self.circuito_abierto = circuito_abierto


class SistemaSaturado(Exception):
    """Mamparo lleno (503 con Retry-After en la API)."""


def _es_falla_del_servidor(exc: BaseException) -> bool:
    """Qué cuenta como 'fallo' para el circuito: red, timeouts y 5xx. NO los 4xx."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


def crear_breaker(nombre: str, fallos: int = 5, reset_segundos: float = 30.0) -> pybreaker.CircuitBreaker:
    return pybreaker.CircuitBreaker(
        fail_max=fallos, reset_timeout=reset_segundos, name=nombre,
        exclude=[lambda e: not _es_falla_del_servidor(e)],  # los 4xx del negocio NO abren el circuito
    )


async def llamar_con_resiliencia(
    nombre: str,
    breaker: pybreaker.CircuitBreaker,
    operacion: Callable[[], Awaitable[T]],
    *,
    idempotente: bool,
    intentos: int = 3,
    espera_inicial: float = 0.2,
    espera_max: float = 1.0,
) -> T:
    """Reintento (solo si es seguro) DENTRO del cortocircuito."""
    reintentos = AsyncRetrying(
        stop=stop_after_attempt(intentos if idempotente else 1),  # el tope de intentos
        wait=wait_exponential(multiplier=espera_inicial, max=espera_max) + wait_random(0, espera_inicial),  # jitter
        retry=retry_if_exception_type(ERRORES_DE_RED),
        reraise=True,
    )

    async def intentar() -> T:
        async for intento in reintentos:
            with intento:
                return await operacion()
        raise AssertionError("inalcanzable")

    try:
        with breaker.calling():  # cuenta éxitos y fallos; abre al llegar a fail_max
            return await intentar()
    except pybreaker.CircuitBreakerError as exc:
        raise DependenciaNoDisponible(nombre, circuito_abierto=True) from exc
    except ERRORES_DE_RED as exc:
        raise DependenciaNoDisponible(nombre) from exc


class Mamparo:
    """Limita la concurrencia: sin cupo se rechaza al instante."""

    def __init__(self, maximo: int) -> None:
        self._sem = asyncio.Semaphore(maximo)

    async def __aenter__(self) -> "Mamparo":
        if self._sem.locked():
            raise SistemaSaturado("Servicio saturado, intente de nuevo")
        await self._sem.acquire()
        return self

    async def __aexit__(self, *_exc) -> None:
        self._sem.release()
