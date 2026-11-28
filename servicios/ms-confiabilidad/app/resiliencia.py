"""Resiliencia de un servicio core (semana 5): mamparo con semáforo en las escrituras.

ms-confiabilidad no llama a otros servicios, así que no necesita reintento ni cortocircuito
(esos son para ms-pagos, ms-pedidos y bff-web). Lo que SÍ necesita es protegerse a sí mismo:
si llegan demasiadas escrituras a la vez, rechaza rápido en vez de colgarse.
"""
import asyncio

from app.errores import SistemaSaturado


class Mamparo:
    """Limita la concurrencia de una operación costosa (mamparo con semáforo)."""

    def __init__(self, maximo: int) -> None:
        # El semáforo cuenta los "cupos": cada escritura toma uno y lo devuelve al terminar
        self._sem = asyncio.Semaphore(maximo)

    async def __aenter__(self) -> "Mamparo":
        # Sin cupos: se rechaza AL INSTANTE (503 + Retry-After). Es mejor decir "ocupado" en
        # milisegundos que dejar la petición colgada esperando y arrastrar al resto del servicio.
        if self._sem.locked():
            raise SistemaSaturado(reintentar_en=1)
        # No hay await entre la comprobación y el acquire, así que nadie más puede colarse en medio
        await self._sem.acquire()
        return self

    async def __aexit__(self, *_exc) -> None:
        # Se libera SIEMPRE (incluso si la escritura falló), si no el mamparo se llenaría para siempre
        self._sem.release()