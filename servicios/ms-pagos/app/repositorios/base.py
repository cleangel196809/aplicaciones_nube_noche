"""Contratos de persistencia (``Protocol``: tipado estructural, sin herencia).

El servicio depende de estas interfaces, no de una implementación concreta.
Hay dos implementaciones intercambiables por configuración
(``PAGOS_TIPO_REPOSITORIO``): ``memoria.py`` (pruebas) y ``sql.py`` (por defecto).
"""

import asyncio
from typing import Protocol

from app.dominio import Autorizacion, EstadoAutorizacion, Evento


class RepositorioAutorizaciones(Protocol):
    async def guardar(self, autorizacion: Autorizacion) -> None:
        """Crea o actualiza la autorización."""
        ...

    async def obtener(self, autorizacion_id: str) -> Autorizacion | None: ...

    async def listar(
        self,
        estado: EstadoAutorizacion | None,
        sku: str | None,
        limite: int,
        desplazamiento: int,
    ) -> tuple[list[Autorizacion], int]:
        """Página filtrada (más recientes primero) y total sin paginar (``X-Total-Count``)."""
        ...

    async def agregar_evento(self, evento: Evento) -> None:
        """Solo agrega: el historial de auditoría nunca se modifica."""
        ...

    async def eventos(self, autorizacion_id: str) -> list[Evento]:
        """Historial en orden cronológico."""
        ...

    async def verificar(self) -> None:
        """Lanza una excepción si el almacén no responde (``/health/ready``)."""
        ...


class AlmacenIdempotencia(Protocol):
    async def buscar(self, clave: str) -> str | None:
        """Devuelve el ``autorizacion_id`` ya creado con esa clave, o ``None``."""
        ...

    async def registrar(self, clave: str, autorizacion_id: str) -> None: ...

    def bloqueo(self, clave: str) -> asyncio.Lock:
        """Candado por clave: dos reintentos simultáneos no crean dos autorizaciones."""
        ...
