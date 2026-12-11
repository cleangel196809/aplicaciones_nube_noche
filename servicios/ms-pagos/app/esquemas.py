"""Contrato HTTP de ms-pagos. Los esquemas de entrada y de salida son distintos."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer

# Internamente Decimal (sin errores de redondeo); en JSON sale como número.
Dinero = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]

EstadoTexto = Literal["AUTORIZADA", "ANULADA"]


class SaludSalida(BaseModel):
    estado: str
    servicio: str


class DiagnosticoSalida(BaseModel):
    """Solo valores no sensibles: nunca se exponen secretos."""

    entorno: str
    nivel_log: str


class AutorizacionCrear(BaseModel):
    """Entrada de ``POST /api/v1/autorizaciones``."""

    model_config = ConfigDict(extra="ignore")  # ley de Postel: tolerante con lo que recibe

    # Solo letras, dígitos y guion: el SKU viaja en la URL hacia catálogo e inventario.
    # Encontrado por Schemathesis: un SKU con caracteres de control producía un 500.
    sku: str = Field(min_length=3, max_length=20, pattern=r"^[A-Za-z0-9-]+$", examples=["CAF-001"])
    unidades: int = Field(ge=1, le=1000, examples=[2])
    medio_pago: Literal["tarjeta", "pse", "efectivo"]
    reserva_id: str | None = Field(
        default=None,
        description="Si viene, ms-pedidos ya reservó: no se verifica el disponible.",
    )


class AutorizacionRespuesta(BaseModel):
    """Salida: nunca se devuelve la entidad de dominio."""

    autorizacion_id: str
    sku: str
    unidades: int
    total: Dinero
    medio_pago: str
    reserva_id: str | None
    estado: EstadoTexto
    creada_en: datetime


class EventoRespuesta(BaseModel):
    """Una línea del historial de auditoría de un pago."""

    estado: EstadoTexto
    fecha: datetime
    sub: str = Field(description="Quién hizo el cambio (reclamación «sub» del token)")
