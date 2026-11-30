"""Implementaciones en memoria (una por proceso; se pierden al reiniciar).

Se usan en las pruebas (``PAGOS_TIPO_REPOSITORIO=memoria``). En ejecución
normal se usa ``sql.py`` para que los datos sobrevivan a un reinicio.
"""

import asyncio
from collections import defaultdict
from dataclasses import replace

from app.dominio import Autorizacion, EstadoAutorizacion, Evento


class RepositorioAutorizacionesMemoria:
    def __init__(self) -> None:
        self._datos: dict[str, Autorizacion] = {}
        self._eventos: defaultdict[str, list[Evento]] = defaultdict(list)

    async def guardar(self, autorizacion: Autorizacion) -> None:
        # Se guarda una copia: igual que una base, no comparte el objeto con quien llama.
        self._datos[autorizacion.autorizacion_id] = replace(autorizacion)

    async def obtener(self, autorizacion_id: str) -> Autorizacion | None:
        guardada = self._datos.get(autorizacion_id)
        return replace(guardada) if guardada else None

    async def listar(
        self,
        estado: EstadoAutorizacion | None,
        sku: str | None,
        limite: int,
        desplazamiento: int,
    ) -> tuple[list[Autorizacion], int]:
        filas = [
            a
            for a in self._datos.values()
            if (estado is None or a.estado == estado) and (sku is None or a.sku == sku)
        ]
        filas.sort(key=lambda a: a.creada_en, reverse=True)
        pagina = filas[desplazamiento : desplazamiento + limite]
        return [replace(a) for a in pagina], len(filas)

    async def agregar_evento(self, evento: Evento) -> None:
        self._eventos[evento.autorizacion_id].append(evento)

    async def eventos(self, autorizacion_id: str) -> list[Evento]:
        return list(self._eventos.get(autorizacion_id, []))

    async def verificar(self) -> None:
        return None


class AlmacenIdempotenciaMemoria:
    def __init__(self) -> None:
        self._claves: dict[str, str] = {}
        self._bloqueos: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def buscar(self, clave: str) -> str | None:
        return self._claves.get(clave)

    async def registrar(self, clave: str, autorizacion_id: str) -> None:
        self._claves.setdefault(clave, autorizacion_id)

    def bloqueo(self, clave: str) -> asyncio.Lock:
        return self._bloqueos[clave]
