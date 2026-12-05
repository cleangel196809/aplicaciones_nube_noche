"""Fixtures compartidas: configuración de prueba, emisor de tokens falso y clientes HTTP."""

import pytest

# TestClient simula peticiones HTTP sin levantar uvicorn
from fastapi.testclient import TestClient

from app import seguridad
from app.config import Configuracion
from app.main import crear_app
from tests.helpers_jwt import Emisor

# Los dos ámbitos del contrato compartido, juntos para los tokens "con todos los permisos"
AMBITOS_TODOS = "confiabilidad:leer confiabilidad:escribir"

# Cuerpo válido de un escenario: la cadena de compra de MercadoAndino (5 servicios al 99,9 %)
SERVICIOS_CADENA = ["bff-web", "ms-pedidos", "ms-catalogo", "ms-inventario", "ms-pagos"]


def cuerpo_escenario(nombre: str = "cadena-compra", slo: float = 0.995, **extra) -> dict:
    """Arma un cuerpo JSON válido; `extra` permite pisar campos (ej: minutos_mes)."""
    cuerpo = {
        "nombre": nombre,
        "slo": slo,
        "servicios": [{"nombre": n, "disponibilidad": 0.999} for n in SERVICIOS_CADENA],
    }
    cuerpo.update(extra)
    return cuerpo


def auth(token: str) -> dict:
    """Cabecera Authorization lista para pasar a una petición."""
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def emisor(monkeypatch) -> Emisor:
    """Emisor de tokens con una clave RSA que nace y muere con la prueba (sin Keycloak ni red)."""
    e = Emisor()
    # Se cambia el cliente JWKS real por uno falso que entrega la clave pública local
    monkeypatch.setattr(seguridad, "_jwks", lambda _url: e.jwks)
    return e


@pytest.fixture
def config() -> Configuracion:
    """Configuración de prueba: repositorio en memoria, seguridad ACTIVA y mamparo de 2 cupos."""
    return Configuracion(
        entorno="test",
        tipo_repositorio="memoria",
        seguridad_activa=True,
        mamparo_max_concurrentes=2,
        pagina_tamano_maximo=50,
    )


@pytest.fixture
def cliente(config, emisor) -> TestClient:
    """Cliente SIN token: sirve para probar el 401 y las rutas públicas."""
    return TestClient(crear_app(config))


@pytest.fixture
def api(config, emisor) -> TestClient:
    """Cliente con un token que trae leer y escribir (Authorization ya viene en cada petición)."""
    token = emisor.token(ambitos=AMBITOS_TODOS, sub="omar.operador")
    return TestClient(crear_app(config), headers=auth(token))
