from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field


class ItemPedido(BaseModel):
    sku: str = Field(min_length=1, max_length=60)
    cantidad: int = Field(gt=0)
    precio_unitario: float = Field(default=0.0, ge=0.0)


class PedidoEntrada(BaseModel):
    cliente_id: str = Field(min_length=1)
    items: list[ItemPedido] = Field(min_length=1)
    nota: str | None = Field(default=None, max_length=200)


class PedidoActualizar(BaseModel):
    nota: str = Field(min_length=1, max_length=200)


class PedidoSalida(BaseModel):
    id: str
    cliente_id: str
    items: list[ItemPedido]
    total: float = 0.0
    estado: Literal["CONFIRMADO", "CANCELADO", "ANULADO"] = "CONFIRMADO"
    nota: str | None = None
    creado_por: str = "sistema"
    cancelado_por: str | None = None
    compensacion_pendiente: bool = False
    creado_en: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
