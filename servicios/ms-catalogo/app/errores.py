class ProductoNoEncontrado(Exception):
    def __init__(self, sku: str) -> None:
        super().__init__(f"El producto con SKU '{sku}' no existe en ms-catalogo")
        self.sku = sku


class ProductoDuplicado(Exception):
    def __init__(self, sku: str) -> None:
        super().__init__(f"Ya existe un producto con el SKU '{sku}'")
        self.sku = sku


class ProductoYaActivo(Exception):
    def __init__(self, sku: str) -> None:
        super().__init__(f"El producto '{sku}' ya se encuentra activo")
        self.sku = sku


class FiltroInvalido(Exception):
    pass


class SistemaSaturado(Exception):
    def __init__(self, reintentar_en: int = 1) -> None:
        super().__init__("Servicio saturado, intente de nuevo")
        self.reintentar_en = reintentar_en
