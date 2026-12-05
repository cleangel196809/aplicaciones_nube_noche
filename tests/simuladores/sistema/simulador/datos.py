"""Datos semilla comunes del grupo (CONVENCIONES §9): los mismos en todos los simuladores."""

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Semilla:
    sku: str
    nombre: str
    precio: Decimal
    categoria: str
    existencias: int


SEMILLAS = (
    Semilla("CAF-001", "Café Huila 500g", Decimal("38500.00"), "bebidas", 100),
    Semilla("PAN-001", "Panela en bloque 1kg", Decimal("6200.00"), "despensa", 50),
    Semilla("CHO-001", "Chocolate de mesa 500g", Decimal("14900.00"), "bebidas", 30),
    Semilla("QUE-001", "Queso campesino 500g", Decimal("16800.00"), "lácteos", 20),
    Semilla("ARE-001", "Arepas de maíz x10", Decimal("9500.00"), "panadería", 80),
)

# El E2E del grupo usa este SKU para probar el 404
SKU_INEXISTENTE = "ZZZ-999"
