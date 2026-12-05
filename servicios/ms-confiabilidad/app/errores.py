"""Excepciones de dominio: errores del negocio, no de HTTP."""


class ValorFueraDeRango(Exception):
    """Un dato no tiene sentido para la fórmula (ej: disponibilidad 1.5 o 0 réplicas)."""

    def __init__(self, campo: str, valor: object, regla: str) -> None:
        self.campo = campo
        self.valor = valor
        self.regla = regla
        super().__init__(f"{campo}={valor} fuera de rango: debe ser {regla}")


class EscenarioNoEncontrado(Exception):
    """No existe un escenario con ese id (el main lo traduce a 404)."""

    def __init__(self, escenario_id: int) -> None:
        super().__init__(f"No existe el escenario {escenario_id}")
        self.escenario_id = escenario_id


class EscenarioDuplicado(Exception):
    """Ya hay un escenario con ese nombre (el main lo traduce a 409)."""

    def __init__(self, nombre: str) -> None:
        super().__init__(f"Ya existe un escenario con el nombre {nombre!r}")
        self.nombre = nombre


class SistemaSaturado(Exception):
    """Mamparo lleno: se rechaza rápido para proteger al resto del servicio (503 + Retry-After)."""

    def __init__(self, reintentar_en: int = 1) -> None:
        super().__init__("Servicio saturado, intente de nuevo")
        self.reintentar_en = reintentar_en


class BaseNoDisponible(Exception):
    """Parcial 3: la base no responde o el circuito está abierto (503 + Retry-After, nunca un 500)."""

    def __init__(self, motivo: str, reintentar_en: int = 5) -> None:
        super().__init__(f"La base de datos no esta disponible: {motivo}")
        self.motivo = motivo
        self.reintentar_en = reintentar_en
