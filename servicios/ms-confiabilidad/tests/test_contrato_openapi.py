"""Contrato: Schemathesis contra el openapi.json del propio servicio (Parcial 3, F3).

Schemathesis lee el openapi.json que publica FastAPI, genera peticiones válidas e inválidas para
CADA ruta y revisa la respuesta:

- not_a_server_error: nunca un 5xx (salvo el 503 documentado del mamparo / base caída).
- status_code_conformance: solo códigos que el contrato menciona (por eso cada ruta tiene `responses`).
- content_type_conformance y response_schema_conformance: el cuerpo tiene la forma declarada.
- response_headers_conformance: las cabeceras documentadas están.
- negative_data_rejection: si el dato NO cumple el esquema, la API lo rechaza (4xx), no lo acepta.
- ignored_auth: sin token la API NO responde como si nada (debe ser 401).

Se deja por fuera `positive_data_acceptance`: hay reglas de negocio que el JSON Schema no puede
expresar (nombres de servicio repetidos en un escenario, página mayor al tope configurado) y ahí
un 422 es la respuesta CORRECTA. Los chequeos con estado (use_after_free...) no aplican a una
sola petición. Esto queda explicado en el ADR-0011.
"""

import pytest
import schemathesis
from hypothesis import HealthCheck, settings
from schemathesis.checks import not_a_server_error
from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    ignored_auth,
    negative_data_rejection,
    response_headers_conformance,
    response_schema_conformance,
    status_code_conformance,
)

from app import seguridad
from app.config import Configuracion
from app.main import crear_app
from tests.conftest import AMBITOS_TODOS
from tests.helpers_jwt import Emisor

CHEQUEOS = [
    not_a_server_error,
    status_code_conformance,
    content_type_conformance,
    response_schema_conformance,
    response_headers_conformance,
    negative_data_rejection,
    ignored_auth,
]

# Un emisor para todo el módulo: el proveedor de autenticación de Schemathesis no recibe fixtures
EMISOR = Emisor()


class TokenDePrueba:
    """Le dice a Schemathesis CÓMO autenticarse (en vez de pegar la cabecera a mano).

    Así Schemathesis sabe que Authorization es la credencial: en los casos negativos que la
    quitan a propósito no la vuelve a poner, y la API debe responder 401.
    """

    def get(self, case, context):
        return EMISOR.token(ambitos=AMBITOS_TODOS)

    def set(self, case, data, context):
        case.headers = case.headers or {}
        case.headers["Authorization"] = f"Bearer {data}"


@pytest.fixture
def esquema_api(monkeypatch):
    # El servicio valida los tokens contra la clave pública del emisor de prueba (sin Keycloak)
    monkeypatch.setattr(seguridad, "_jwks", lambda _url: EMISOR.jwks)
    # Mamparo amplio: Schemathesis no mide saturación, mide el contrato
    config = Configuracion(entorno="test", tipo_repositorio="memoria", seguridad_activa=True)
    esquema = schemathesis.openapi.from_asgi("/openapi.json", crear_app(config))
    esquema.auth()(TokenDePrueba)
    return esquema


esquema = schemathesis.pytest.from_fixture("esquema_api")


@esquema.parametrize()
@settings(
    max_examples=30,
    derandomize=True,  # mismos casos en cada corrida: si falla en CI, falla igual en mi PC
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow, HealthCheck.filter_too_much],
)
def test_la_api_cumple_su_openapi(case):
    case.call_and_validate(checks=CHEQUEOS)
