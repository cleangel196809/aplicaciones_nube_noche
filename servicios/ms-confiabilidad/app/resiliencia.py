"""Resiliencia de un servicio core (semana 5).

ms-confiabilidad no llama a otros servicios, pero sí depende de UNA cosa: su base de datos.
Por eso tiene dos protecciones:

- Mamparo (Parcial 2): si llegan demasiadas escrituras a la vez, rechaza rápido en vez de colgarse.
- Circuito hacia la base (Parcial 3): si la base falla varias veces seguidas, deja de insistir
  por un rato y responde 503 al instante, en vez de dejar cada petición esperando un timeout.

¿Por qué un circuito propio y no pybreaker? Lo probé primero, pero al leer su código vi que
`CircuitBreaker.call` hace `with self._lock: return self.state.call(...)`: guarda el candado
MIENTRAS corre la consulta, así que todas las consultas del pod pasan en fila india. Con la base
caída cada una tarda el timeout (2 s) y las demás esperan detrás. Este circuito solo usa el
candado para cambiar de estado (microsegundos); la consulta corre fuera de él. ADR-0016.
"""

import asyncio
import math
import threading
import time
from collections.abc import Callable
from typing import Any, TypeVar

from app.dominio.modelos import Escenario
from app.errores import (
    BaseNoDisponible,
    EscenarioDuplicado,
    EscenarioNoEncontrado,
    SistemaSaturado,
    ValorFueraDeRango,
)
from app.repositorios.base import RepositorioEscenarios

R = TypeVar("R")

CERRADO = "closed"
ABIERTO = "open"
MEDIO_ABIERTO = "half-open"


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

    async def __aexit__(self, *_exc: object) -> None:
        # Se libera SIEMPRE (incluso si la escritura falló), si no el mamparo se llenaría para siempre
        self._sem.release()


class CircuitoAbierto(Exception):
    """El circuito no deja pasar la llamada: se falla sin tocar la base."""

    def __init__(self, reintentar_en: int) -> None:
        super().__init__(f"circuito abierto, reintentar en {reintentar_en} s")
        self.reintentar_en = reintentar_en


class Circuito:
    """Cortacircuitos de tres estados, seguro entre hilos.

    - Cerrado: todo pasa. Cuenta fallos SEGUIDOS; al llegar a `fallos_max` se abre.
    - Abierto: nada pasa durante `reset_segundos` (CircuitoAbierto al instante).
    - Medio abierto: pasado ese tiempo deja pasar UNA llamada de prueba. Si sale bien se cierra;
      si falla, vuelve a abrirse otros `reset_segundos`.

    `ignorar`: excepciones que NO son falla de la base (un 404 o un 409 significan que la base
    sí respondió). `reloj` se inyecta en las pruebas para no tener que dormir de verdad.
    """

    def __init__(
        self,
        fallos_max: int,
        reset_segundos: float,
        ignorar: tuple[type[BaseException], ...] = (),
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._fallos_max = fallos_max
        self._reset = reset_segundos
        self._ignorar = ignorar
        self._reloj = reloj
        self._candado = threading.Lock()
        self._fallos = 0
        self._abierto_desde: float | None = None  # None = cerrado
        self._prueba_en_curso = False

    def _estado(self) -> str:
        # Se llama SIEMPRE con el candado tomado
        if self._abierto_desde is None:
            return CERRADO
        if self._reloj() - self._abierto_desde >= self._reset:
            return MEDIO_ABIERTO
        return ABIERTO

    @property
    def estado(self) -> str:
        with self._candado:
            return self._estado()

    def _reintentar_en(self) -> int:
        # Segundos que faltan para el medio abierto (mínimo 1: Retry-After es un entero positivo)
        if self._abierto_desde is None:
            return 1
        falta = self._reset - (self._reloj() - self._abierto_desde)
        return max(1, math.ceil(falta))

    def _pedir_paso(self) -> None:
        with self._candado:
            estado = self._estado()
            if estado == CERRADO:
                return
            if estado == MEDIO_ABIERTO and not self._prueba_en_curso:
                self._prueba_en_curso = True  # solo UNA llamada de prueba a la vez
                return
            raise CircuitoAbierto(self._reintentar_en())

    def _exito(self) -> None:
        with self._candado:
            self._fallos = 0
            self._abierto_desde = None
            self._prueba_en_curso = False

    def _fallo(self) -> None:
        with self._candado:
            self._prueba_en_curso = False
            if self._abierto_desde is not None:
                # Falló la prueba (o una llamada que empezó antes de abrirse): otro periodo abierto
                self._abierto_desde = self._reloj()
                return
            self._fallos += 1
            if self._fallos >= self._fallos_max:
                self._abierto_desde = self._reloj()

    def llamar(self, operacion: Callable[..., R], *args: Any) -> R:
        self._pedir_paso()
        try:
            resultado = operacion(*args)  # la consulta corre FUERA del candado
        except self._ignorar:
            self._exito()  # error de negocio: la base respondió bien
            raise
        except Exception:
            self._fallo()
            raise
        self._exito()
        return resultado


class RepositorioConCircuito:
    """Decorador del repositorio: mismo contrato (Protocol), pero cada llamada pasa por el circuito.

    Abierto el circuito, la API responde 503 + Retry-After en milisegundos (BaseNoDisponible).
    """

    def __init__(
        self,
        repo: RepositorioEscenarios,
        fallos: int,
        reset_segundos: float,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._repo = repo
        self.circuito = Circuito(
            fallos,
            reset_segundos,
            ignorar=(EscenarioNoEncontrado, EscenarioDuplicado, ValorFueraDeRango),
            reloj=reloj,
        )

    @property
    def estado(self) -> str:
        """closed, open o half-open (se muestra en /diagnostico y en el experimento de caos)."""
        return self.circuito.estado

    def _llamar(self, operacion: Callable[..., R], *args: Any) -> R:
        try:
            return self.circuito.llamar(operacion, *args)
        except CircuitoAbierto as exc:
            raise BaseNoDisponible("circuito abierto", reintentar_en=exc.reintentar_en) from exc

    def listar(self, limite: int, desplazamiento: int) -> tuple[list[Escenario], int]:
        return self._llamar(self._repo.listar, limite, desplazamiento)

    def obtener(self, escenario_id: int) -> Escenario:
        return self._llamar(self._repo.obtener, escenario_id)

    def crear(self, escenario: Escenario) -> Escenario:
        return self._llamar(self._repo.crear, escenario)

    def reemplazar(self, escenario_id: int, escenario: Escenario) -> Escenario:
        return self._llamar(self._repo.reemplazar, escenario_id, escenario)

    def eliminar(self, escenario_id: int) -> None:
        self._llamar(self._repo.eliminar, escenario_id)

    def contar(self) -> int:
        return self._llamar(self._repo.contar)
