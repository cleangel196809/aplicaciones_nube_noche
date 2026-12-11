"""Cliente de ms-inventario: solo le interesa el disponible de un SKU.

ms-inventario exige el ámbito ``inventario:leer``: se reenvía el token del
usuario que hizo la compra (propagación de identidad, semana 7).
"""

from urllib.parse import quote

from app.clientes.base import Dependencia, obtener_json
from app.errores import DependenciaRespondioMal, ProductoNoEncontrado


class ClienteInventario:
    def __init__(self, dependencia: Dependencia, autorizacion: str | None = None) -> None:
        self._dep = dependencia
        self._autorizacion = autorizacion  # cabecera "Authorization: Bearer ..." del usuario

    async def disponible(self, sku: str) -> int:
        """``GET {url_base}/existencias/{sku}`` → ``disponible``."""
        datos = await obtener_json(
            self._dep, f"/existencias/{quote(sku, safe='')}", self._autorizacion
        )
        if datos is None:
            raise ProductoNoEncontrado(sku)
        try:
            return int(datos["disponible"])
        except (KeyError, TypeError, ValueError) as exc:
            raise DependenciaRespondioMal(self._dep.nombre) from exc
