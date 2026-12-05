"""Modelos del dominio: datos planos de un escenario, sin HTTP ni base de datos.

Los repositorios (memoria o SQL) devuelven estos objetos, así la capa de servicio
no sabe cuál de los dos está debajo (patrón repositorio de la semana 2).
"""

# dataclass crea __init__, __repr__ e __eq__ automáticamente a partir de los campos
from dataclasses import dataclass, field

# datetime para guardar cuándo se creó el escenario
from datetime import UTC, datetime


@dataclass(frozen=True, slots=True)
class ServicioEscenario:
    """Un eslabón de la cadena: un servicio con su disponibilidad y sus réplicas."""

    nombre: str
    disponibilidad: float
    replicas: int = 1


@dataclass(slots=True)
class Escenario:
    """Un escenario guardado: '¿y si pagos tuviera dos réplicas?'."""

    nombre: str
    slo: float
    servicios: list[ServicioEscenario]
    minutos_mes: int | None = None
    creado_por: str = "desconocido"
    # UTC con zona horaria: así la fecha significa lo mismo en cualquier servidor (y SQLModel la exige)
    creado_en: datetime = field(default_factory=lambda: datetime.now(UTC))
    # id=None significa "todavía no se guardó"; el repositorio le pone el número real
    id: int | None = None
