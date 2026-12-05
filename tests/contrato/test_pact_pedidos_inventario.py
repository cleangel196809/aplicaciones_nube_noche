"""Contrato Pact entre ms-pedidos (consumidor) y ms-inventario (proveedor) · Parcial 3, A10 F3.

¿Por qué Pact si ya está Schemathesis? Schemathesis revisa que cada servicio cumpla SU PROPIO
openapi.json. Si inventario renombra `disponible` a `stock` y regenera su openapi, Schemathesis
sigue en verde... y pedidos se rompe en producción. Pact guarda lo que pedidos REALMENTE manda y
lee, y se lo exige a inventario antes de desplegar (ADR-0011).

1. Consumidor: el código real del simulador de pedidos hace compras. Sus llamadas a inventario van
   a un servidor falso de Pact que responde lo acordado. Sale pacts/ms-pedidos-ms-inventario.json.
2. Proveedor: el verificador de Pact repite esas peticiones contra el simulador de inventario
   (uvicorn en un hilo, puerto libre) y compara cada respuesta con lo acordado.
3. Ruptura a propósito: el mismo inventario respondiendo `stock` en vez de `disponible` NO pasa.
   Esta prueba corre en la etapa «contrato» de la CI, antes de construir imágenes y desplegar.
"""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from pact import Pact, Verifier, match
from pruebas.conftest import AUDIENCIA, EMISOR, armar_sistema
from simulador import inventario
from simulador.emisor import JwksLocal, LlaveFirma

PACTS = Path(__file__).parent / "pacts"
ARCHIVO = PACTS / "ms-pedidos-ms-inventario.json"
RESERVA_ID = "5b0c6a8e-3f1d-4c2a-9e7b-2d4f6a8c0e11"  # el id que el servidor falso le da a pedidos
COMPRA = {"sku": "CAF-001", "unidades": 2, "medio_pago": "tarjeta"}
# Cualquier JWT con forma de JWT: el verificador del proveedor lo cambia por uno firmado de verdad
TOKEN = match.regex(
    "Bearer eyJhbGciOiJSUzI1NiJ9.e30.firma", regex=r"^Bearer [A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+$"
)


# ---------- 1. Lo que pedidos espera de inventario ----------


def contrato() -> Pact:
    pact = Pact("ms-pedidos", "ms-inventario").with_specification("V4")
    reservas = "/api/v1/existencias/{}/reservas"
    (
        pact.upon_receiving("una reserva que alcanza")
        .given("el SKU tiene unidades disponibles", sku="CAF-001", disponible=10)
        .with_request("POST", reservas.format("CAF-001"))
        .with_header("Authorization", TOKEN)
        .with_body({"unidades": 2}, content_type="application/json")
        .will_respond_with(201)
        # Pedidos lee estos dos campos y nada más: el id para compensar y `disponible` para el aviso
        # de stock bajo. Lo demás que inventario mande no está en el contrato y puede cambiar.
        .with_body({"reserva_id": match.uuid(RESERVA_ID), "disponible": match.int(8)}, content_type="application/json")
    )
    (
        pact.upon_receiving("una reserva que no alcanza")
        .given("el SKU tiene unidades disponibles", sku="CAF-001", disponible=1)
        .with_request("POST", reservas.format("CAF-001"))
        .with_header("Authorization", TOKEN)
        .with_body({"unidades": 5}, content_type="application/json")
        .will_respond_with(409)
        # El 409 lleva las unidades REALES: pedidos se las pasa tal cual a quien compra
        .with_body({"detail": match.str("Stock insuficiente para CAF-001"), "disponible": match.int(1)})
    )
    (
        pact.upon_receiving("una reserva de un SKU sin existencias")
        .given("el SKU no tiene existencias", sku="ZZZ-999")
        .with_request("POST", reservas.format("ZZZ-999"))
        .with_header("Authorization", TOKEN)
        .with_body({"unidades": 1}, content_type="application/json")
        .will_respond_with(404)
    )
    (
        pact.upon_receiving("la liberación de una reserva (compensación de la saga)")
        .given("existe una reserva", sku="CAF-001", reserva_id=RESERVA_ID, unidades=2)
        .with_request("DELETE", f"{reservas.format('CAF-001')}/{RESERVA_ID}")
        .with_header("Authorization", TOKEN)
        .will_respond_with(204)
    )
    return pact


class HaciaPact(httpx.AsyncBaseTransport):
    """Lo que pedidos manda a http://ms-inventario/... sale por un socket real al servidor de Pact."""

    def __init__(self, base: str) -> None:
        self._base = httpx.URL(base)
        self._real = httpx.AsyncHTTPTransport()

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        request.url = request.url.copy_with(scheme=self._base.scheme, host=self._base.host, port=self._base.port)
        return await self._real.handle_async_request(request)


async def test_pedidos_deja_escrito_lo_que_necesita_de_inventario() -> None:
    pact = contrato()
    # raises=True: si pedidos manda algo distinto de lo acordado o no hace alguna llamada, falla aquí
    with pact.serve() as servidor:
        sistema = armar_sistema()  # catálogo, pagos y Keycloak en memoria; inventario es el de Pact
        sistema.red.apps["ms-inventario"] = HaciaPact(str(servidor.url))  # type: ignore[assignment]
        async with sistema.cliente("ms-pedidos") as pedidos:
            pedidos.headers.update(sistema.auth())
            r = await pedidos.post("/api/v1/pedidos", json=COMPRA)
            assert (r.status_code, r.json()["estado"]) == (201, "CONFIRMADO")
            r = await pedidos.post("/api/v1/pedidos", json={**COMPRA, "unidades": 5})
            assert (r.status_code, r.json()["disponible"]) == (409, 1)  # el disponible real llega a quien compra
            r = await pedidos.post("/api/v1/pedidos", json={**COMPRA, "sku": "ZZZ-999", "unidades": 1})
            assert r.status_code == 404
            sistema.red.caidos.add("ms-pagos")  # sin pagos, la saga compensa: libera la reserva
            r = await pedidos.post("/api/v1/pedidos", json=COMPRA)
            assert r.status_code == 503
    pact.write_file(PACTS, overwrite=True)


# ---------- 2. Inventario cumple lo que pedidos espera ----------


@contextmanager
def servido(app: Any) -> Iterator[str]:
    """Sirve la app con uvicorn en un hilo y un puerto libre: el verificador de Pact habla HTTP de verdad."""
    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", lifespan="off"))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    limite = time.monotonic() + 10
    while not servidor.started:
        if time.monotonic() > limite or not hilo.is_alive():
            raise RuntimeError("uvicorn no arrancó")
        time.sleep(0.02)
    puerto = servidor.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{puerto}"
    finally:
        servidor.should_exit = True
        hilo.join(timeout=10)


def estados_del_proveedor(app: Any) -> Callable[[str, dict[str, Any] | None], None]:
    """Prepara a inventario para cada interacción (los `given` del contrato)."""
    existencias: dict[str, dict[str, Any]] = app.state.existencias
    reservas: dict[str, dict[str, Any]] = app.state.reservas

    def preparar(state: str, parameters: dict[str, Any] | None) -> None:
        datos = parameters or {}
        sku = str(datos.get("sku", ""))
        reservas.clear()
        existencias.pop(sku, None)
        if state == "el SKU tiene unidades disponibles":
            existencias[sku] = {"sku": sku, "bodega": "BOG-01", "cantidad": int(datos["disponible"]), "reservadas": 0}
        elif state == "existe una reserva":
            unidades = int(datos["unidades"])
            existencias[sku] = {"sku": sku, "bodega": "BOG-01", "cantidad": 10, "reservadas": unidades}
            reservas[str(datos["reserva_id"])] = {"reserva_id": datos["reserva_id"], "sku": sku, "unidades": unidades}
        elif state != "el SKU no tiene existencias":
            raise ValueError(f"Estado del proveedor desconocido: {state}")

    return preparar


def token_de_pedidos(llave: LlaveFirma) -> str:
    ahora = int(time.time())
    carga = {"iss": EMISOR, "aud": AUDIENCIA, "sub": "ms-pedidos", "azp": "ms-pedidos",
             "scope": "inventario:reservar inventario:leer", "iat": ahora, "exp": ahora + 300}  # fmt: skip
    return llave.firmar(carga)


def verificador(url: str, app: Any, llave: LlaveFirma) -> Verifier:
    return (
        Verifier("ms-inventario", host="127.0.0.1")
        .add_transport(url=url)
        .add_source(ARCHIVO)
        .state_handler(estados_del_proveedor(app))
        # El token del contrato es un ejemplo: aquí va uno firmado por la llave de esta prueba
        .add_custom_header("Authorization", f"Bearer {token_de_pedidos(llave)}")
    )


def inventario_de_prueba(llave: LlaveFirma) -> Any:
    config = inventario.Configuracion(entorno="test", emisor=EMISOR, audiencia=AUDIENCIA)
    return inventario.crear_app(config, jwks=JwksLocal(llave))


def test_inventario_cumple_el_contrato_de_pedidos() -> None:
    llave = LlaveFirma()
    app = inventario_de_prueba(llave)
    with servido(app) as url:
        verificador(url, app, llave).verify()  # lanza RuntimeError si alguna interacción no cumple


# ---------- 3. Romperlo a propósito: el cambio en vivo de la sustentación ----------


class RenombrarCampo:
    """Simula el cambio del compañero: inventario responde `stock` donde antes decía `disponible`."""

    def __init__(self, app: Any, viejo: str, nuevo: str) -> None:
        self.app, self.state = app, app.state
        self._viejo, self._nuevo = f'"{viejo}"'.encode(), f'"{nuevo}"'.encode()

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        inicio: dict[str, Any] = {}
        partes: list[bytes] = []

        async def enviar(mensaje: dict[str, Any]) -> None:
            if mensaje["type"] == "http.response.start":
                inicio.update(mensaje)
                return
            partes.append(mensaje.get("body", b""))
            if mensaje.get("more_body"):
                return
            cuerpo = b"".join(partes).replace(self._viejo, self._nuevo)
            cabeceras = [(k, v) for k, v in inicio["headers"] if k.lower() != b"content-length"]
            await send({**inicio, "headers": [*cabeceras, (b"content-length", str(len(cuerpo)).encode())]})
            await send({"type": "http.response.body", "body": cuerpo})

        await self.app(scope, receive, enviar)


def test_si_inventario_renombra_disponible_a_stock_el_contrato_falla() -> None:
    llave = LlaveFirma()
    roto = RenombrarCampo(inventario_de_prueba(llave), "disponible", "stock")
    with servido(roto) as url:
        prueba = verificador(url, roto, llave)
        with pytest.raises(RuntimeError):
            prueba.verify()
    salida = prueba.output(strip_ansi=True)
    # El verificador dice exactamente qué se rompió: el campo que pedidos lee ya no viene
    assert "disponible" in salida
    assert "una reserva que alcanza" in salida and "una reserva que no alcanza" in salida
