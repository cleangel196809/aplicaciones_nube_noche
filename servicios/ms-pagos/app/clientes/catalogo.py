"""Cliente de ms-catalogo: solo le interesa el precio de un SKU (lectura pública)."""

from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from app.clientes.base import Dependencia, obtener_json
from app.errores import DependenciaRespondioMal, ProductoNoEncontrado


class ClienteCatalogo:
    def __init__(self, dependencia: Dependencia) -> None:
        self._dep = dependencia

    async def precio(self, sku: str) -> Decimal:
        """``GET {url_base}/productos/{sku}`` → ``precio`` como ``Decimal``."""
        datos = await obtener_json(self._dep, f"/productos/{quote(sku, safe='')}")
        if datos is None:
            raise ProductoNoEncontrado(sku)
        try:
            # str() evita arrastrar errores de float (38500.1 → Decimal("38500.1")).
            return Decimal(str(datos["precio"]))
        except (KeyError, InvalidOperation) as exc:
            raise DependenciaRespondioMal(self._dep.nombre) from exc
