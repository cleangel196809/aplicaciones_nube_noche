"""Entidades de dominio. Nunca se devuelven tal cual por HTTP: las rutas usan esquemas."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import uuid4


def ahora() -> datetime:
    return datetime.now(UTC)


class EstadoAutorizacion(StrEnum):
    AUTORIZADA = "AUTORIZADA"
    ANULADA = "ANULADA"


@dataclass
class Autorizacion:
    sku: str
    unidades: int
    total: Decimal
    medio_pago: str
    reserva_id: str | None = None
    estado: EstadoAutorizacion = EstadoAutorizacion.AUTORIZADA
    autorizacion_id: str = field(default_factory=lambda: str(uuid4()))
    creada_en: datetime = field(default_factory=ahora)
    actualizada_en: datetime = field(default_factory=ahora)

    def anular(self) -> bool:
        """Idempotente: devuelve ``True`` solo si el estado cambió.

        Anular dos veces deja el mismo estado y no genera un segundo evento.
        """
        if self.estado == EstadoAutorizacion.ANULADA:
            return False
        self.estado = EstadoAutorizacion.ANULADA
        self.actualizada_en = ahora()
        return True


@dataclass(frozen=True)
class Evento:
    """Constancia de auditoría: qué estado tomó un pago, cuándo y quién lo hizo.

    Los eventos solo se agregan; nunca se modifican ni se borran.
    """

    autorizacion_id: str
    estado: EstadoAutorizacion
    sub: str  # identificador del usuario (reclamación «sub» del token)
    fecha: datetime = field(default_factory=ahora)
