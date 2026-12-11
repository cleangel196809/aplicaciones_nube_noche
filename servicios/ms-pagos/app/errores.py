"""Excepciones de dominio de ms-pagos.

La capa de servicio lanza estas excepciones (nunca ``HTTPException``) y
``main.py`` las traduce al código HTTP correspondiente, siempre con la clave
``detail`` y, cuando aplica, campos adicionales (``extra``).
"""

from typing import Any


class ErrorDominio(Exception):
    """Base de todas las excepciones de ms-pagos."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail

    def extra(self) -> dict[str, Any]:
        """Campos adicionales que acompañan a ``detail`` en la respuesta."""
        return {}

    def encabezados(self) -> dict[str, str]:
        """Cabeceras HTTP adicionales (por ejemplo ``Retry-After``)."""
        return {}


# --- Reglas de negocio -------------------------------------------------------


class ProductoNoEncontrado(ErrorDominio):
    """El SKU no existe en ms-catalogo o en ms-inventario → 404."""

    def __init__(self, sku: str) -> None:
        super().__init__(f"No existe el producto con SKU {sku}")
        self.sku = sku


class AutorizacionNoEncontrada(ErrorDominio):
    """→ 404."""

    def __init__(self, autorizacion_id: str) -> None:
        super().__init__(f"No existe la autorizacion {autorizacion_id}")


class LimiteFueraDeRango(ErrorDominio):
    """El ``limite`` del listado está fuera de 1..``PAGOS_PAGINA_TAMANO_MAXIMO`` → 422."""

    def __init__(self, limite: int, maximo: int) -> None:
        super().__init__(f"limite debe estar entre 1 y {maximo} (recibido: {limite})")


class StockInsuficiente(ErrorDominio):
    """El disponible es menor que las unidades pedidas → 409."""

    def __init__(self, sku: str, solicitado: int, disponible: int) -> None:
        super().__init__(f"Stock insuficiente para {sku}")
        self.sku = sku
        self.solicitado = solicitado
        self.disponible = disponible

    def extra(self) -> dict[str, Any]:
        return {"sku": self.sku, "solicitado": self.solicitado, "disponible": self.disponible}


class PagoRechazado(ErrorDominio):
    """El total supera ``PAGOS_MONTO_MAXIMO`` → 402."""

    def __init__(self) -> None:
        super().__init__("Pago rechazado")

    def extra(self) -> dict[str, Any]:
        return {"estado": "RECHAZADA"}


# --- Fallos de las dependencias ---------------------------------------------


class DependenciaNoDisponible(ErrorDominio):
    """Conexión rechazada, sin DNS, sin poder conectar a tiempo o circuito abierto → 503.

    Con el circuito abierto se responde en milisegundos, sin tocar la red, y
    ``Retry-After`` indica cuándo vale la pena volver a intentar.
    """

    def __init__(
        self, servicio: str, circuito_abierto: bool = False, reintentar_en: int = 5
    ) -> None:
        sufijo = " (circuito abierto)" if circuito_abierto else ""
        super().__init__(f"{servicio} no disponible{sufijo}")
        self.servicio = servicio
        self.circuito_abierto = circuito_abierto
        self.reintentar_en = reintentar_en

    def encabezados(self) -> dict[str, str]:
        return {"Retry-After": str(self.reintentar_en)}


class DependenciaSinRespuesta(ErrorDominio):
    """Conectó, pero no respondió a tiempo (lectura) → 504."""

    def __init__(self, servicio: str) -> None:
        super().__init__(f"{servicio} no respondio")
        self.servicio = servicio


class DependenciaRespondioMal(ErrorDominio):
    """La dependencia devolvió 5xx o una respuesta inesperada → 502."""

    def __init__(self, servicio: str) -> None:
        super().__init__(f"{servicio} respondio mal")
        self.servicio = servicio


class AccesoDenegadoPorDependencia(ErrorDominio):
    """La dependencia rechazó el token reenviado del usuario (401/403) → 403.

    No es una falla técnica: el usuario no tiene permiso en ese otro servicio.
    """

    def __init__(self, servicio: str) -> None:
        super().__init__(f"{servicio} rechazó el acceso con el token del usuario")
        self.servicio = servicio


class SolicitudEnCurso(ErrorDominio):
    """Otra réplica está procesando la misma ``Idempotency-Key`` → 409.

    El cliente reintenta tras ``Retry-After`` y recibe el mismo pago: nunca dos cobros.
    """

    def __init__(self, reintentar_en: int = 1) -> None:
        super().__init__("Ya hay una autorizacion en curso con esa Idempotency-Key")
        self.reintentar_en = reintentar_en

    def encabezados(self) -> dict[str, str]:
        return {"Retry-After": str(self.reintentar_en)}


class SistemaSaturado(ErrorDominio):
    """Mamparo lleno: se rechaza rápido para proteger al resto del servicio → 503."""

    def __init__(self, reintentar_en: int = 1) -> None:
        super().__init__("Servicio saturado, intente de nuevo")
        self.reintentar_en = reintentar_en

    def encabezados(self) -> dict[str, str]:
        return {"Retry-After": str(self.reintentar_en)}
