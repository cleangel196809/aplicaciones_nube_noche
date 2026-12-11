"""Resiliencia de las llamadas salientes (semana 5): reintento con jitter,
cortocircuito por dependencia y mamparo.

Reglas (CONVENCIONES-P2 §5 y ficha A03):

- Solo se reintentan las CONSULTAS (GET a catálogo e inventario), y solo ante
  errores de RED o de lectura agotada. Un 404 o un 409 es una respuesta del
  negocio: reintentarlo no cambia nada.
- Un cortocircuito POR dependencia: si inventario falla, catálogo sigue igual.
  Cuentan como fallo la red, el timeout y el 5xx; nunca los 4xx.
- Con el circuito abierto se responde 503 en milisegundos, sin tocar la red.
- Todo cabe en un presupuesto total menor que el timeout de quien nos llama.
"""

import asyncio
from collections.abc import Awaitable, Callable

import httpx
import pybreaker
from tenacity import (
    AsyncRetrying,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
    wait_random,
)

from app.errores import DependenciaNoDisponible, DependenciaSinRespuesta, SistemaSaturado

# Errores de red reintentables (no incluyen respuestas HTTP del negocio).
ERRORES_REINTENTABLES = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.RemoteProtocolError,
)


def es_falla_del_servidor(exc: BaseException) -> bool:
    """Qué cuenta como fallo para el cortocircuito: red, timeouts y 5xx. NO los 4xx."""
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    # TimeoutError = se agotó el presupuesto total (asyncio.timeout). Hallazgo en kind:
    # con ms-inventario en 0 réplicas la conexión no se rechaza, se queda esperando, y
    # ese caso no contaba como fallo: el circuito nunca se abría (8 intentos de ~3 s).
    return isinstance(exc, (httpx.TransportError, TimeoutError))


def crear_breaker(nombre: str, fallos: int, reset_segundos: float) -> pybreaker.CircuitBreaker:
    return pybreaker.CircuitBreaker(
        fail_max=fallos,
        reset_timeout=reset_segundos,
        name=nombre,
        exclude=[lambda e: not es_falla_del_servidor(e)],  # los 4xx no abren el circuito
    )


async def consultar_con_resiliencia[T](
    servicio: str,
    breaker: pybreaker.CircuitBreaker,
    operacion: Callable[[], Awaitable[T]],
    *,
    intentos: int,
    presupuesto_segundos: float,
    espera_inicial: float = 0.2,
    espera_max: float = 1.0,
) -> T:
    """Ejecuta una CONSULTA idempotente con reintento DENTRO del cortocircuito.

    - Circuito abierto → ``DependenciaNoDisponible(circuito_abierto=True)`` al instante.
    - Errores de red tras agotar los intentos → ``DependenciaNoDisponible``.
    - Se agotó el presupuesto total o la lectura → ``DependenciaSinRespuesta`` (504).
    - Cualquier otra excepción (4xx, 5xx) sube tal cual para que la traduzca el cliente.
    """
    reintentos = AsyncRetrying(
        stop=stop_after_attempt(intentos),
        # espera exponencial + jitter: evita que todos los clientes reintenten a la vez
        wait=wait_exponential(multiplier=espera_inicial, max=espera_max)
        + wait_random(0, espera_inicial),
        retry=retry_if_exception_type(ERRORES_REINTENTABLES),
        reraise=True,
    )

    ultimo_error: list[BaseException] = []  # el error del último intento fallido

    async def intentar() -> T:
        async for intento in reintentos:
            with intento:
                try:
                    return await operacion()
                except Exception as exc:
                    ultimo_error.append(exc)
                    raise
        raise AssertionError("inalcanzable")  # pragma: no cover

    reintentar_en = max(1, round(breaker.reset_timeout))
    try:
        with breaker.calling():  # cuenta éxitos y fallos; abre al llegar a fail_max
            async with asyncio.timeout(presupuesto_segundos):
                return await intentar()
    except pybreaker.CircuitBreakerError as exc:
        raise DependenciaNoDisponible(
            servicio, circuito_abierto=True, reintentar_en=reintentar_en
        ) from exc
    except TimeoutError as exc:
        # Se acabó el presupuesto. El código depende de POR QUÉ fallaban los intentos:
        # si nunca se logró conectar es «no disponible» (503), no «lento» (504).
        # Pasa en Windows, donde un puerto cerrado tarda ~2 s en rechazar la conexión.
        if ultimo_error and isinstance(
            ultimo_error[-1], (httpx.ConnectError, httpx.ConnectTimeout)
        ):
            raise DependenciaNoDisponible(servicio) from exc
        raise DependenciaSinRespuesta(servicio) from exc
    except (httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
        raise DependenciaSinRespuesta(servicio) from exc
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.RemoteProtocolError) as exc:
        raise DependenciaNoDisponible(servicio) from exc


class Mamparo:
    """Limita cuántas autorizaciones se procesan a la vez (semáforo).

    Si está lleno, rechaza en ~50 ms con 503 y ``Retry-After`` en vez de encolar
    peticiones hasta agotar la memoria o el pool de conexiones.
    """

    def __init__(self, maximo: int) -> None:
        self._sem = asyncio.Semaphore(maximo)

    async def __aenter__(self) -> "Mamparo":
        try:
            await asyncio.wait_for(self._sem.acquire(), timeout=0.05)
        except TimeoutError as exc:
            raise SistemaSaturado(reintentar_en=1) from exc
        return self

    async def __aexit__(self, *_exc) -> None:
        self._sem.release()
