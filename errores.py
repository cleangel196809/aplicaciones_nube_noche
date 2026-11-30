class PedidoNoEncontrado(Exception):
    def __init__(self, pedido_id: str) -> None:
        super().__init__(f"No existe el pedido {pedido_id}")
        self.pedido_id = pedido_id


class ConflictoEstadoPedido(Exception):
    def __init__(self, detalle: str) -> None:
        super().__init__(detalle)
        self.detalle = detalle


class TransicionInvalida(ConflictoEstadoPedido):
    def __init__(self, actual: str, destino: str) -> None:
        super().__init__(f"Transicion no permitida: {actual} -> {destino}")
        self.actual = actual
        self.destino = destino


class DependenciaNoDisponible(Exception):
    def __init__(self, servicio: str, circuito_abierto: bool = False, reintentar_en: int = 5) -> None:
        sufijo = " (circuito abierto)" if circuito_abierto else ""
        super().__init__(f"{servicio} no disponible{sufijo}")
        self.servicio = servicio
        self.circuito_abierto = circuito_abierto
        self.reintentar_en = reintentar_en


class ErrorNegocioDependencia(Exception):
    def __init__(self, status_code: int, detalle: str) -> None:
        super().__init__(detalle)
        self.status_code = status_code
        self.detalle = detalle
