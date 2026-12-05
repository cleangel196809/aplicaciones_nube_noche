"""Integración con httpx.AsyncClient (Parcial 3, F3).

La app real (rutas, seguridad, servicio y repositorio) en el mismo proceso, sin red: el
transporte ASGI le entrega cada petición directamente a FastAPI. A diferencia de TestClient,
aquí sí se pueden lanzar varias peticiones A LA VEZ con asyncio.gather.
"""

import asyncio

import httpx
import pytest

from app.main import crear_app
from tests.conftest import AMBITOS_TODOS, auth, cuerpo_escenario

URL = "/api/v1/escenarios"


@pytest.fixture
async def cliente_async(config, emisor):
    token = emisor.token(ambitos=AMBITOS_TODOS, sub="ana.cliente")
    transporte = httpx.ASGITransport(app=crear_app(config))
    async with httpx.AsyncClient(transport=transporte, base_url="http://prueba", headers=auth(token)) as cliente:
        yield cliente


async def test_ciclo_completo_de_un_escenario(cliente_async):
    r = await cliente_async.post(URL, json=cuerpo_escenario())
    assert r.status_code == 201
    ubicacion = r.headers["Location"]
    creado = (await cliente_async.get(ubicacion)).json()
    assert creado["creado_por"] == "ana.cliente"  # sale del token, no del cuerpo
    # Cambio en vivo de la sustentación: más réplicas de ms-pagos y el servicio recalcula
    r = await cliente_async.patch(ubicacion, json={"replicas": {"ms-pagos": 3}})
    assert r.status_code == 200
    assert r.json()["disponibilidad_total"] > creado["disponibilidad_total"]
    assert (await cliente_async.delete(ubicacion)).status_code == 204
    assert (await cliente_async.get(ubicacion)).status_code == 404


async def test_creaciones_simultaneas_con_el_mismo_nombre_solo_una_gana(cliente_async):
    # 10 creaciones A LA VEZ con el mismo nombre: exactamente una 201; las demás 409 (nombre
    # repetido) o 503 (el mamparo de prueba tiene 2 cupos). Nunca dos escenarios iguales ni un 500.
    respuestas = await asyncio.gather(*(cliente_async.post(URL, json=cuerpo_escenario()) for _ in range(10)))
    codigos = [r.status_code for r in respuestas]
    assert codigos.count(201) == 1
    assert set(codigos) <= {201, 409, 503}
    assert (await cliente_async.get(URL)).headers["X-Total-Count"] == "1"


async def test_sin_token_es_401_con_www_authenticate(config, emisor):
    transporte = httpx.ASGITransport(app=crear_app(config))
    async with httpx.AsyncClient(transport=transporte, base_url="http://prueba") as anonimo:
        r = await anonimo.get(URL)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"].startswith("Bearer")
