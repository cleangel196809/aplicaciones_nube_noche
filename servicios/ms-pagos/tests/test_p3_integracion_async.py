"""Proyecto final · F3: integración con ``httpx.AsyncClient`` + ``ASGITransport``.

La aplicación real (rutas, servicio, repositorio en memoria) se prueba sin abrir
un puerto. Solo se simula la RED hacia catálogo e inventario (``MockTransport``);
el repositorio no se simula (es el de memoria, real): nunca ambos a la vez.
"""

from collections.abc import AsyncIterator

import httpx
import pytest

from app.dependencias import obtener_http
from app.main import crear_app
from tests.conftest import dependencias_sanas

CUERPO = {"sku": "CAF-001", "unidades": 2, "medio_pago": "tarjeta"}


@pytest.fixture
async def cliente() -> AsyncIterator[httpx.AsyncClient]:
    app = crear_app()
    red_falsa = httpx.AsyncClient(transport=httpx.MockTransport(dependencias_sanas))
    app.dependency_overrides[obtener_http] = lambda: red_falsa
    async with app.router.lifespan_context(app):  # el mismo arranque que en el pod
        transporte = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transporte, base_url="http://ms-pagos") as c:
            yield c
    await red_falsa.aclose()


async def test_autorizar_201_y_consultar_200(cliente):
    r = await cliente.post("/api/v1/autorizaciones", json=CUERPO)
    assert r.status_code == 201
    pago = r.json()
    assert pago["total"] == 77000.0 and pago["estado"] == "AUTORIZADA"
    r = await cliente.get(f"/api/v1/autorizaciones/{pago['autorizacion_id']}")
    assert r.status_code == 200


async def test_misma_clave_mismo_resultado(cliente):
    cabecera = {"Idempotency-Key": "p3-misma-clave"}
    r1 = await cliente.post("/api/v1/autorizaciones", json=CUERPO, headers=cabecera)
    r2 = await cliente.post("/api/v1/autorizaciones", json=CUERPO, headers=cabecera)
    assert (r1.status_code, r2.status_code) == (201, 201)
    assert r1.json() == r2.json()
    assert r2.headers.get("idempotent-replayed") == "true"
    listado = await cliente.get("/api/v1/autorizaciones")
    assert listado.headers["x-total-count"] == "1"


async def test_409_por_stock_insuficiente_con_contenido(cliente):
    r = await cliente.post("/api/v1/autorizaciones", json={**CUERPO, "unidades": 101})
    assert r.status_code == 409
    assert r.json() == {
        "detail": "Stock insuficiente para CAF-001",
        "sku": "CAF-001",
        "solicitado": 101,
        "disponible": 100,
    }


async def test_402_404_y_422(cliente):
    caro = await cliente.post("/api/v1/autorizaciones", json={**CUERPO, "unidades": 99})
    assert caro.status_code == 402  # 99 x 38 500 supera PAGOS_MONTO_MAXIMO
    assert (
        await cliente.post("/api/v1/autorizaciones", json={**CUERPO, "sku": "NO-1"})
    ).status_code == 404
    assert (
        await cliente.post("/api/v1/autorizaciones", json={"sku": "CAF-001"})
    ).status_code == 422


async def test_sondas_live_y_ready(cliente):
    assert (await cliente.get("/health/live")).json()["estado"] == "activo"
    assert (await cliente.get("/health/ready")).json()["estado"] == "lista"


async def test_parametro_desconocido_422(cliente):
    r = await cliente.get("/api/v1/autorizaciones?limit=5")
    assert r.status_code == 422
    assert "limit" in r.json()["detail"]
