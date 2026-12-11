"""D3 · Registro en Consul con la comprobación de readiness."""

import httpx
from fastapi.testclient import TestClient

from app.config import Configuracion
from app.registro_consul import carga_registro


def test_carga_registra_readiness_e_id_unico(monkeypatch):
    monkeypatch.setenv("NOMBRE_SERVICIO", "ms-pagos")
    monkeypatch.setenv("HOST_ANUNCIADO", "ms-pagos-1")
    monkeypatch.setenv("PUERTO_SERVICIO", "8014")
    monkeypatch.setenv("PESO_SERVICIO", "2")
    carga = carga_registro(Configuracion())
    assert carga["ID"] == "ms-pagos-ms-pagos-1-8014"
    assert carga["Address"] == "ms-pagos-1"  # nunca localhost dentro de un contenedor
    assert carga["Check"]["HTTP"] == "http://ms-pagos-1:8014/health/ready"
    assert "peso=2" in carga["Tags"]


def test_registra_al_arrancar_y_cancela_al_apagar(monkeypatch):
    from app import main as modulo_main

    monkeypatch.setenv("CONSUL_URL", "http://consul:8500")
    llamadas: list[str] = []

    def consul(request: httpx.Request) -> httpx.Response:
        llamadas.append(f"{request.method} {request.url.path}")
        return httpx.Response(200)

    # El cliente del lifespan habla con un Consul simulado.
    monkeypatch.setattr(
        modulo_main,
        "crear_cliente_http",
        lambda _cfg: httpx.AsyncClient(transport=httpx.MockTransport(consul)),
    )
    with TestClient(modulo_main.crear_app()) as c:
        assert c.get("/health").status_code == 200
        assert llamadas == ["PUT /v1/agent/service/register"]
    assert llamadas[-1].startswith("PUT /v1/agent/service/deregister/ms-pagos-")


def test_consul_caido_no_impide_arrancar(monkeypatch):
    from app import main as modulo_main

    monkeypatch.setenv("CONSUL_URL", "http://consul:8500")

    def caido(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    monkeypatch.setattr(
        modulo_main,
        "crear_cliente_http",
        lambda _cfg: httpx.AsyncClient(transport=httpx.MockTransport(caido)),
    )
    with TestClient(modulo_main.crear_app()) as c:
        assert c.get("/health").status_code == 200
