"""D5 · Seguridad: 401, 403, ámbitos pagos:*, sub en los eventos y token reenviado."""

import httpx
import pytest
from pydantic import ValidationError

from app.config import Configuracion
from tests.conftest import dependencias_sanas
from tests.helpers_jwt import Emisor

URL = "/api/v1/autorizaciones"
VALIDA = {"sku": "CAF-001", "unidades": 2, "medio_pago": "tarjeta"}
TODOS = "pagos:autorizar pagos:leer pagos:anular"


@pytest.fixture
def emisor(monkeypatch) -> Emisor:
    """Activa la seguridad y reemplaza el JWKS de Keycloak por una clave local de prueba."""
    e = Emisor()
    monkeypatch.setenv("PAGOS_SEGURIDAD_ACTIVA", "true")
    monkeypatch.setattr("app.seguridad._jwks", lambda: e.jwks)
    return e


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_sin_token_401_con_www_authenticate(cliente_con, emisor):
    r = cliente_con().post(URL, json=VALIDA)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    "fabricar",
    [
        lambda e: e.token(ambitos=TODOS, expira_en=-10),  # expirado
        lambda e: e.token(ambitos=TODOS, aud="otra-api"),  # audiencia equivocada
        lambda e: e.token(ambitos=TODOS, iss="http://evil/realms/x"),  # emisor falso
        lambda e: e.token(ambitos=TODOS, algoritmo="HS256"),  # confusión de algoritmo
        lambda e: e.token_none(TODOS),  # alg=none
        lambda e: Emisor().token(ambitos=TODOS),  # firmado con otra clave
    ],
    ids=["expirado", "audiencia", "emisor", "hs256", "alg-none", "otra-clave"],
)
def test_tokens_invalidos_401(cliente_con, emisor, fabricar):
    r = cliente_con().post(URL, json=VALIDA, headers=bearer(fabricar(emisor)))
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"].startswith('Bearer error="invalid_token"')


def test_sin_ambito_403_con_mensaje(cliente_con, emisor):
    c = cliente_con()
    r = c.post(URL, json=VALIDA, headers=bearer(emisor.token(ambitos="pagos:leer")))
    assert r.status_code == 403
    assert r.json() == {"detail": "Se requiere el ambito pagos:autorizar"}
    r = c.get(URL, headers=bearer(emisor.token(ambitos="pagos:autorizar")))
    assert r.status_code == 403
    assert r.json()["detail"] == "Se requiere el ambito pagos:leer"


def test_eventos_guardan_quien_autorizo_y_quien_anulo(cliente_con, emisor):
    c = cliente_con()
    ana = emisor.token(ambitos="pagos:autorizar pagos:leer", sub="ana.cliente")
    omar = emisor.token(ambitos="pagos:anular", sub="omar.operador")

    r = c.post(URL, json=VALIDA, headers=bearer(ana))
    assert r.status_code == 201
    id_ = r.json()["autorizacion_id"]

    # ana no puede anular; omar sí
    assert c.put(f"{URL}/{id_}/anulacion", headers=bearer(ana)).status_code == 403
    assert c.put(f"{URL}/{id_}/anulacion", headers=bearer(omar)).status_code == 200

    eventos = c.get(f"{URL}/{id_}/eventos", headers=bearer(ana)).json()
    assert [(e["estado"], e["sub"]) for e in eventos] == [
        ("AUTORIZADA", "ana.cliente"),  # autorizada_por
        ("ANULADA", "omar.operador"),  # anulada_por
    ]


def test_token_del_usuario_se_reenvia_solo_a_inventario(cliente_con, emisor):
    vistos: dict[int, str | None] = {}

    def manejador(request: httpx.Request) -> httpx.Response:
        vistos[request.url.port] = request.headers.get("Authorization")
        return dependencias_sanas(request)

    token = emisor.token(ambitos=TODOS)
    r = cliente_con(manejador).post(URL, json=VALIDA, headers=bearer(token))
    assert r.status_code == 201
    assert vistos[8002] == f"Bearer {token}"  # inventario exige inventario:leer del usuario
    assert vistos[8001] is None  # catálogo es público: no se le envía el token


def test_inventario_rechaza_el_token_403(cliente_con, emisor):
    def manejador(request: httpx.Request) -> httpx.Response:
        if request.url.port == 8002:
            return httpx.Response(403, json={"detail": "Se requiere el ambito inventario:leer"})
        return dependencias_sanas(request)

    r = cliente_con(manejador).post(URL, json=VALIDA, headers=bearer(emisor.token(ambitos=TODOS)))
    assert r.status_code == 403
    assert "ms-inventario" in r.json()["detail"]


def test_salud_no_exige_token(cliente_con, emisor):
    c = cliente_con()
    assert c.get("/health").status_code == 200
    assert c.get("/health/ready").status_code == 200


@pytest.mark.parametrize("entorno", ["dev", "prod"])
def test_seguridad_no_se_puede_apagar_fuera_de_local(monkeypatch, entorno):
    monkeypatch.setenv("PAGOS_ENTORNO", entorno)
    monkeypatch.setenv("PAGOS_SEGURIDAD_ACTIVA", "false")
    with pytest.raises(ValidationError):
        Configuracion()
