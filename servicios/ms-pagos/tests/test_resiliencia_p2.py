"""D3 · Resiliencia: reintento con jitter, cortocircuito por dependencia y mamparo."""

import asyncio
import time

import httpx
import pytest

from tests.conftest import dependencias_sanas

URL = "/api/v1/autorizaciones"
VALIDA = {"sku": "CAF-001", "unidades": 2, "medio_pago": "tarjeta"}


def inventario_que_falla(contador: list[int], fallos: int | None = None):
    """Inventario rechaza la conexión las primeras ``fallos`` veces (None = siempre)."""

    def manejador(request: httpx.Request) -> httpx.Response:
        if request.url.port == 8002:
            contador.append(1)
            if fallos is None or len(contador) <= fallos:
                raise httpx.ConnectError("Connection refused", request=request)
        return dependencias_sanas(request)

    return manejador


def test_reintento_recupera_un_fallo_transitorio(cliente_con):
    llamadas: list[int] = []
    r = cliente_con(inventario_que_falla(llamadas, fallos=2)).post(URL, json=VALIDA)
    assert r.status_code == 201
    assert len(llamadas) == 3  # 2 fallos de red + 1 éxito


def test_errores_del_negocio_no_se_reintentan(cliente_con):
    llamadas: list[int] = []

    def manejador(request: httpx.Request) -> httpx.Response:
        llamadas.append(request.url.port)
        return dependencias_sanas(request)

    r = cliente_con(manejador).post(URL, json={**VALIDA, "sku": "ZZZ-999"})
    assert r.status_code == 404
    assert llamadas.count(8001) == 1  # el 404 de catálogo se acepta a la primera


def test_5xx_no_se_reintenta_pero_cuenta_para_el_circuito(cliente_con, monkeypatch):
    monkeypatch.setenv("PAGOS_BREAKER_FALLOS", "2")
    llamadas: list[int] = []

    def manejador(request: httpx.Request) -> httpx.Response:
        if request.url.port == 8002:
            llamadas.append(1)
            return httpx.Response(500)
        return dependencias_sanas(request)

    c = cliente_con(manejador)
    assert c.post(URL, json=VALIDA).status_code == 502
    assert len(llamadas) == 1  # un 5xx no se reintenta
    r = c.post(URL, json=VALIDA)
    assert r.status_code == 503 and "circuito abierto" in r.json()["detail"]


def test_circuito_abierto_responde_503_rapido_sin_tocar_la_red(cliente_con, monkeypatch):
    monkeypatch.setenv("PAGOS_BREAKER_FALLOS", "2")
    monkeypatch.setenv("PAGOS_BREAKER_RESET_SEGUNDOS", "30")
    llamadas: list[int] = []
    c = cliente_con(inventario_que_falla(llamadas))

    # Fallo 1: inventario caído con el circuito cerrado → 503 normal, en menos de 4 s.
    inicio = time.perf_counter()
    r = c.post(URL, json=VALIDA)
    assert r.status_code == 503
    assert r.json()["detail"] == "ms-inventario no disponible"
    assert time.perf_counter() - inicio < 4

    # Fallo 2: alcanza BREAKER_FALLOS y el circuito se abre.
    c.post(URL, json=VALIDA)
    llamadas_al_abrir = len(llamadas)

    # Con el circuito abierto: 503 con nombre del servicio, Retry-After y < 1 s, sin red.
    inicio = time.perf_counter()
    r = c.post(URL, json=VALIDA)
    duracion = time.perf_counter() - inicio
    assert r.status_code == 503
    assert r.json() == {"detail": "ms-inventario no disponible (circuito abierto)"}
    assert r.headers["Retry-After"] == "30"
    assert duracion < 1
    assert len(llamadas) == llamadas_al_abrir  # ni siquiera intentó conectar


def test_circuito_es_por_dependencia(cliente_con, monkeypatch):
    """Con inventario abierto, una compra con reserva (solo catálogo) sigue funcionando."""
    monkeypatch.setenv("PAGOS_BREAKER_FALLOS", "1")
    c = cliente_con(inventario_que_falla([]))
    c.post(URL, json=VALIDA)  # abre el circuito de inventario
    r = c.post(URL, json={**VALIDA, "reserva_id": "res-1"})
    assert r.status_code == 201


def test_circuito_se_cierra_tras_el_reset(cliente_con, monkeypatch):
    monkeypatch.setenv("PAGOS_BREAKER_FALLOS", "1")
    monkeypatch.setenv("PAGOS_BREAKER_RESET_SEGUNDOS", "0.3")
    estado = {"caido": True}

    def manejador(request: httpx.Request) -> httpx.Response:
        if request.url.port == 8002 and estado["caido"]:
            raise httpx.ConnectError("Connection refused", request=request)
        return dependencias_sanas(request)

    c = cliente_con(manejador)
    c.post(URL, json=VALIDA)
    assert "circuito abierto" in c.post(URL, json=VALIDA).json()["detail"]

    estado["caido"] = False  # inventario vuelve
    time.sleep(0.35)  # pasa el reset: el circuito deja pasar una petición de prueba
    assert c.post(URL, json=VALIDA).status_code == 201
    assert c.post(URL, json=VALIDA).status_code == 201  # cerrado de nuevo


def test_404_no_abre_el_circuito(cliente_con, monkeypatch):
    monkeypatch.setenv("PAGOS_BREAKER_FALLOS", "2")
    c = cliente_con()
    for _ in range(5):
        assert c.post(URL, json={**VALIDA, "sku": "ZZZ-999"}).status_code == 404
    assert c.post(URL, json=VALIDA).status_code == 201


def test_mamparo_lleno_responde_503_con_retry_after(cliente_con, monkeypatch):
    monkeypatch.setenv("PAGOS_MAMPARO_MAX_CONCURRENTES", "1")
    c = cliente_con()

    async def ocupar():
        async with c.app.state.mamparo:
            await asyncio.sleep(0.5)

    # Ocupamos el único cupo desde el bucle del servidor y probamos una petición.
    c.portal.start_task_soon(ocupar)
    time.sleep(0.05)
    r = c.post(URL, json=VALIDA)
    assert r.status_code == 503
    assert r.headers["Retry-After"] == "1"


def test_conexion_lenta_que_falla_agota_presupuesto_y_responde_503(cliente_con, monkeypatch):
    """Como en Windows: cada intento tarda en rechazar la conexión. Aunque se agote
    el presupuesto, la causa es «no se pudo conectar» → 503, no 504."""
    monkeypatch.setenv("PAGOS_TIMEOUT_READ", "1.0")  # presupuesto total de 1 s

    async def conexion_lenta(request: httpx.Request) -> httpx.Response:
        if request.url.port == 8002:
            await asyncio.sleep(0.45)
            raise httpx.ConnectTimeout("timed out", request=request)
        return dependencias_sanas(request)

    inicio = time.perf_counter()
    r = cliente_con(conexion_lenta).post(URL, json=VALIDA)
    assert r.status_code == 503
    assert r.json()["detail"] == "ms-inventario no disponible"
    assert time.perf_counter() - inicio < 2


def test_lectura_lenta_agota_presupuesto_y_responde_504(cliente_con, monkeypatch):
    monkeypatch.setenv("PAGOS_TIMEOUT_READ", "0.5")

    async def lectura_lenta(request: httpx.Request) -> httpx.Response:
        if request.url.port == 8002:
            await asyncio.sleep(2)
        return dependencias_sanas(request)

    r = cliente_con(lectura_lenta).post(URL, json=VALIDA)
    assert r.status_code == 504
    assert r.json()["detail"] == "ms-inventario no respondio"


async def test_presupuesto_agotado_cuenta_como_fallo_y_abre_el_circuito():
    """Hallazgo del experimento en kind: una dependencia que no rechaza la conexión,
    solo la deja colgada, agota el presupuesto (TimeoutError). Eso también es una
    falla de la dependencia y debe abrir el circuito, para responder en milisegundos."""
    import asyncio as _asyncio

    import pybreaker

    from app.errores import DependenciaNoDisponible, DependenciaSinRespuesta
    from app.resiliencia import consultar_con_resiliencia, crear_breaker

    breaker = crear_breaker("ms-inventario", fallos=2, reset_segundos=30)

    async def colgada():
        await _asyncio.sleep(1)

    # 1.er fallo: se agotó el presupuesto → 504.
    with pytest.raises(DependenciaSinRespuesta):
        await consultar_con_resiliencia(
            "ms-inventario", breaker, colgada, intentos=1, presupuesto_segundos=0.05
        )
    # 2.º fallo: llega al umbral; pybreaker abre el circuito en esa misma llamada → 503.
    with pytest.raises(DependenciaNoDisponible):
        await consultar_con_resiliencia(
            "ms-inventario", breaker, colgada, intentos=1, presupuesto_segundos=0.05
        )
    assert breaker.current_state == pybreaker.STATE_OPEN
    # Con el circuito abierto ya no se espera el presupuesto: responde al instante.
    inicio = _asyncio.get_running_loop().time()
    with pytest.raises(DependenciaNoDisponible) as error:
        await consultar_con_resiliencia(
            "ms-inventario", breaker, colgada, intentos=1, presupuesto_segundos=0.05
        )
    assert error.value.circuito_abierto
    assert _asyncio.get_running_loop().time() - inicio < 0.02
