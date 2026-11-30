from app.errores import TransicionInvalida

TRANSICIONES_VALIDAS: dict[str, frozenset[str]] = {
    "CONFIRMADO": frozenset({"CANCELADO", "ANULADO"}),
    "CANCELADO": frozenset(),
    "ANULADO": frozenset(),
}


def transicionar(estado_actual: str, estado_destino: str) -> str:
    if estado_actual == estado_destino:
        return estado_destino
    if estado_destino not in TRANSICIONES_VALIDAS.get(estado_actual, frozenset()):
        raise TransicionInvalida(estado_actual, estado_destino)
    return estado_destino
