import pytest

from app.errores import SistemaSaturado
from app.resiliencia import Mamparo
from tests.conftest import auth

URL = "/api/v1/productos"
PROD = {
    "sku": "ARR-001",
    "nombre": "Arroz Premium 1kg",
    "descripcion": "Grano entero",
    "categoria": "granos",
    "precio": 4500.0,
}


def test_lectura_publica_y_total_count(cliente, emisor):
    h = auth(emisor.token(ambitos="catalogo:escribir"))
    cliente.post(URL, json=PROD, headers=h)
    r = cliente.get(URL, params={"q": "arroz", "limite": 10, "desplazamiento": 0})
    assert r.status_code == 200
    assert r.headers["X-Total-Count"] == "1"
    assert r.json()[0]["sku"] == "ARR-001"


def test_sin_token_401_con_www_authenticate(cliente):
    r = cliente.post(URL, json=PROD)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"].startswith("Bearer")


def test_ambito_insuficiente_403(cliente, emisor):
    r = cliente.post(URL, json=PROD, headers=auth(emisor.token(ambitos="pedidos:leer")))
    assert r.status_code == 403
    assert "catalogo:escribir" in r.json()["detail"]


@pytest.mark.parametrize(
    "kw", [{"expira_en": -10}, {"aud": "otra-api"}, {"algoritmo": "HS256"}]
)
def test_token_invalido_401(cliente, emisor, kw):
    r = cliente.post(
        URL, json=PROD, headers=auth(emisor.token(ambitos="catalogo:escribir", **kw))
    )
    assert r.status_code == 401


def test_alg_none_rechazado(cliente, emisor):
    r = cliente.post(
        URL, json=PROD, headers=auth(emisor.token_none("catalogo:escribir"))
    )
    assert r.status_code == 401


def test_put_patch_parcial_y_vacio_422(cliente, emisor):
    h = auth(emisor.token(ambitos="catalogo:escribir"))
    r = cliente.post(URL, json=PROD, headers=h)
    assert r.status_code == 201 and r.headers["Location"] == "/api/v1/productos/ARR-001"
    assert cliente.patch(f"{URL}/ARR-001", json={}, headers=h).status_code == 422
    p = cliente.patch(f"{URL}/ARR-001", json={"precio": 5200.0}, headers=h)
    assert p.status_code == 200 and p.json()["precio"] == 5200.0
    u = cliente.put(
        f"{URL}/ARR-001",
        json={
            "nombre": "Arroz Integral",
            "descripcion": "Nuevo",
            "categoria": "granos",
            "precio": 6000.0,
        },
        headers=h,
    )
    assert u.status_code == 200 and u.json()["nombre"] == "Arroz Integral"


def test_precio_min_mayor_que_max_422(cliente):
    r = cliente.get(URL, params={"precio_min": 5000, "precio_max": 1000})
    assert r.status_code == 422


def test_borrado_logico_sku_ocupado_y_restauracion(cliente, emisor):
    esc = auth(emisor.token(ambitos="catalogo:escribir"))
    eli = auth(emisor.token(ambitos="catalogo:eliminar"))
    cliente.post(URL, json=PROD, headers=esc)
    assert cliente.delete(f"{URL}/ARR-001", headers=esc).status_code == 403
    assert cliente.delete(f"{URL}/ARR-001", headers=eli).status_code == 204
    assert cliente.get(f"{URL}/ARR-001").status_code == 404
    assert cliente.post(URL, json=PROD, headers=esc).status_code == 409
    assert (
        cliente.get(URL, params={"incluir_inactivos": True}).json()[0]["activo"]
        is False
    )
    assert cliente.post(f"{URL}/ARR-001/restauracion", headers=eli).status_code == 200
    assert cliente.post(f"{URL}/ARR-001/restauracion", headers=eli).status_code == 409


def test_health_live_ready_y_metrics(cliente):
    assert cliente.get("/health/live").status_code == 200
    assert cliente.get("/health/ready").status_code == 200
    assert "catalogo_productos_activos" in cliente.get("/metrics").text


@pytest.mark.asyncio
async def test_mamparo_satura_con_503():
    m = Mamparo(1)
    async with m:
        with pytest.raises(SistemaSaturado):
            async with m:
                pass
