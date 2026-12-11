"""Proyecto final · F3: prueba de contrato con Schemathesis sobre ``/openapi.json``.

Schemathesis lee el contrato que publica ms-pagos y genera cientos de peticiones
(válidas y en los bordes). Falla si el servicio responde 5xx, un código que el
contrato no declara o un cuerpo que no cumple el esquema. Si alguien cambia un
campo sin actualizar el contrato, esta prueba se pone roja ANTES de desplegar.
"""

import httpx
import pytest
import schemathesis
from hypothesis import HealthCheck, settings

from app.dependencias import obtener_http
from app.main import crear_app
from tests.conftest import dependencias_sanas
from tests.helpers_jwt import Emisor


def _app():
    app = crear_app()
    red_falsa = httpx.AsyncClient(transport=httpx.MockTransport(dependencias_sanas))
    app.dependency_overrides[obtener_http] = lambda: red_falsa
    return app


# DELETE se excluye a propósito: su único comportamiento es 405 + Allow (un pago no
# se borra, ADR-008), y Schemathesis toma cualquier 4xx a una petición válida como
# rechazo. Ese caso lo cubre test_crud_p2.py::test_delete_responde_405_con_allow.
schema = schemathesis.openapi.from_asgi("/openapi.json", _app()).exclude(method="DELETE")


@pytest.fixture
def token(monkeypatch) -> str:
    """Seguridad ENCENDIDA, con un JWKS local: el contrato incluye el 401/403."""
    emisor = Emisor()
    monkeypatch.setenv("PAGOS_SEGURIDAD_ACTIVA", "true")
    monkeypatch.setattr("app.seguridad._jwks", lambda: emisor.jwks)
    return emisor.token(ambitos="pagos:autorizar pagos:leer pagos:anular", sub="schemathesis")


@schema.parametrize()
# derandomize: los mismos ejemplos en cada corrida (prueba determinista, nunca intermitente).
@settings(max_examples=25, deadline=None, derandomize=True, suppress_health_check=list(HealthCheck))
def test_el_servicio_cumple_su_contrato(case, token):
    case.call_and_validate(headers={"Authorization": f"Bearer {token}"})
