import pytest
from fastapi.testclient import TestClient

from app import seguridad
from app.config import ConfiguracionCatalogo
from app.main import crear_app
from app.repositorios.sql import RepositorioCatalogoSQL, crear_motor
from app.servicios.catalogo import ServicioCatalogo
from tests.helpers_jwt import Emisor


@pytest.fixture
def emisor(monkeypatch) -> Emisor:
    e = Emisor()
    monkeypatch.setattr(seguridad, "_jwks", lambda: e.jwks)
    return e


@pytest.fixture
def cliente(monkeypatch, emisor):
    cfg = ConfiguracionCatalogo(
        entorno="test",
        seguridad_activa=True,
        tipo_repositorio="sql",
        url_bd="sqlite://",
        mamparo_max_concurrentes=2,
        consul_url="",
    )
    monkeypatch.setattr("app.main.get_configuracion", lambda: cfg)
    monkeypatch.setattr("app.seguridad.get_configuracion", lambda: cfg)
    monkeypatch.setattr("app.dependencias.get_configuracion", lambda: cfg)
    svc = ServicioCatalogo(
        RepositorioCatalogoSQL(crear_motor("sqlite://"), sembrar=False),
        maximo=50,
    )
    return TestClient(crear_app(svc))


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}
