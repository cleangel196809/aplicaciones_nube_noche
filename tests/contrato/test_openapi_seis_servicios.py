"""Schemathesis sobre los seis openapi.json · Parcial 3, A10 F3.

Cada servicio se arma EN MEMORIA, sin red ni Docker: los cinco simuladores del sistema (conectados
entre sí por la red falsa de sus pruebas) y el ms-confiabilidad real de A06 con repositorio en
memoria. Schemathesis lee el /openapi.json de cada uno, genera peticiones válidas e inválidas para
CADA ruta y revisa la respuesta con los mismos chequeos que usa A06 (ADR-0011):

- not_a_server_error: nunca un 5xx con todo arriba.
- status_code_conformance: solo códigos que el contrato menciona.
- content_type_conformance y response_schema_conformance: el cuerpo tiene la forma declarada.
- response_headers_conformance: las cabeceras documentadas llegan.
- negative_data_rejection: un dato que NO cumple el esquema se rechaza con 4xx, no se acepta.
- ignored_auth: sin token la ruta protegida responde 401, no como si nada.

Esto prueba que cada servicio cumple SU contrato. Que pedidos e inventario sigan entendiéndose
cuando uno cambia lo prueba Pact (test_pact_pedidos_inventario.py).
"""

from collections.abc import Callable
from typing import Any

import pytest
import schemathesis
from hypothesis import HealthCheck, settings
from pruebas.conftest import Sistema, armar_sistema
from schemathesis.checks import not_a_server_error
from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    ignored_auth,
    negative_data_rejection,
    response_headers_conformance,
    response_schema_conformance,
    status_code_conformance,
)

from helpers_jwt import Emisor

CHEQUEOS = [
    not_a_server_error,
    status_code_conformance,
    content_type_conformance,
    response_schema_conformance,
    response_headers_conformance,
    negative_data_rejection,
    ignored_auth,
]
AJUSTES = settings(
    max_examples=25,
    derandomize=True,  # los mismos casos en cada corrida: si falla en la CI, falla igual en mi PC
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow, HealthCheck.filter_too_much],
)


def con_token(esquema: Any, firmar: Callable[[], str]) -> Any:
    """Le dice a Schemathesis CÓMO autenticarse: en los casos que quitan el token a propósito no lo
    vuelve a poner, y ahí la API debe responder 401 (chequeo ignored_auth)."""

    class Token:
        def get(self, case: Any, context: Any) -> str:
            return firmar()

        def set(self, case: Any, data: str, context: Any) -> None:
            case.headers = case.headers or {}
            case.headers["Authorization"] = f"Bearer {data}"

    esquema.auth()(Token)
    return esquema


def esquema_de(sistema: Sistema, host: str) -> Any:
    return con_token(schemathesis.openapi.from_asgi("/openapi.json", sistema.apps[host]), sistema.token)


# Un sistema nuevo por prueba: lo que Schemathesis crea o borra en un servicio no afecta a los demás
@pytest.fixture
def sistema() -> Sistema:
    return armar_sistema()


@pytest.fixture
def esquema_catalogo(sistema: Sistema) -> Any:
    return esquema_de(sistema, "ms-catalogo")


@pytest.fixture
def esquema_inventario(sistema: Sistema) -> Any:
    return esquema_de(sistema, "ms-inventario")


@pytest.fixture
def esquema_pagos(sistema: Sistema) -> Any:
    return esquema_de(sistema, "ms-pagos")


@pytest.fixture
def esquema_pedidos(sistema: Sistema) -> Any:
    return esquema_de(sistema, "ms-pedidos")


@pytest.fixture
def esquema_bff(sistema: Sistema) -> Any:
    return esquema_de(sistema, "bff-web")


@pytest.fixture
def esquema_confiabilidad(monkeypatch: pytest.MonkeyPatch) -> Any:
    # El ms-confiabilidad REAL (A06), con repositorio en memoria y tokens de un emisor de prueba
    from app import seguridad
    from app.config import Configuracion
    from app.main import crear_app

    emisor = Emisor()
    monkeypatch.setattr(seguridad, "_jwks", lambda _url: emisor.jwks)
    config = Configuracion(entorno="test", tipo_repositorio="memoria", seguridad_activa=True)
    esquema = schemathesis.openapi.from_asgi("/openapi.json", crear_app(config))
    return con_token(esquema, lambda: emisor.token(ambitos="confiabilidad:leer confiabilidad:escribir"))


def prueba_de_contrato(fixture: str) -> Callable[..., None]:
    """Una prueba de Schemathesis por servicio (cada ruta del openapi.json queda como un caso)."""
    esquema = schemathesis.pytest.from_fixture(fixture)

    @esquema.parametrize()
    @AJUSTES
    def prueba(case: Any) -> None:
        case.call_and_validate(checks=CHEQUEOS)

    return prueba


test_catalogo_cumple_su_openapi = prueba_de_contrato("esquema_catalogo")
test_inventario_cumple_su_openapi = prueba_de_contrato("esquema_inventario")
test_pagos_cumple_su_openapi = prueba_de_contrato("esquema_pagos")
test_pedidos_cumple_su_openapi = prueba_de_contrato("esquema_pedidos")
test_bff_cumple_su_openapi = prueba_de_contrato("esquema_bff")
test_confiabilidad_cumple_su_openapi = prueba_de_contrato("esquema_confiabilidad")
