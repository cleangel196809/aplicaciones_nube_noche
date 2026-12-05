"""Pruebas de resiliencia (semana 5): el circuito abre y cierra, el reintento tiene tope, el mamparo
responde 503 con Retry-After y la dependencia caída responde en menos de 4 s.

Ningún test espera 30 segundos reales: el tiempo de reinicio del circuito (`reset_segundos`) es
un parámetro, así que aquí se usan 0,05 s. Eso es justo lo que se explica en la sustentación.
"""
import asyncio
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from simuladores.resiliencia import (
    DependenciaNoDisponible,
    Mamparo,
    SistemaSaturado,
    crear_breaker,
    llamar_con_resiliencia,
)


def cliente(manejador) -> httpx.AsyncClient:
    """Cliente httpx cuya 'red' es una función nuestra: así se simulan caídas sin servicios reales."""
    return httpx.AsyncClient(transport=httpx.MockTransport(manejador), base_url="http://dependencia")


class Contador:
    """Cuenta cuántas veces se llamó a la dependencia."""

    def __init__(self) -> None:
        self.n = 0


def siempre_caida(contador: Contador):
    def manejador(_req):
        contador.n += 1
        raise httpx.ConnectError("caido")

    return manejador


# ---------- Reintento ----------


async def test_reintento_se_recupera_si_la_dependencia_vuelve():
    contador = Contador()

    def manejador(_req):
        contador.n += 1
        if contador.n < 3:
            raise httpx.ConnectError("caido")
        return httpx.Response(200, json={"ok": True})

    async with cliente(manejador) as c:
        r = await llamar_con_resiliencia("ms-inventario", crear_breaker("inv", fallos=10), lambda: c.get("/x"),
                                         idempotente=True, espera_inicial=0.001, espera_max=0.002)
    assert r.json() == {"ok": True} and contador.n == 3


async def test_el_reintento_tiene_tope_de_intentos():
    contador = Contador()
    async with cliente(siempre_caida(contador)) as c:
        with pytest.raises(DependenciaNoDisponible):
            await llamar_con_resiliencia("ms-inventario", crear_breaker("inv", fallos=50), lambda: c.get("/x"),
                                         idempotente=True, intentos=3, espera_inicial=0.001, espera_max=0.002)
    assert contador.n == 3  # ni uno más: sin tope sería una tormenta de reintentos


async def test_un_post_sin_idempotency_key_no_se_reintenta():
    contador = Contador()
    async with cliente(siempre_caida(contador)) as c:
        with pytest.raises(DependenciaNoDisponible):
            await llamar_con_resiliencia("ms-pagos", crear_breaker("pagos", fallos=50), lambda: c.post("/x"),
                                         idempotente=False)
    assert contador.n == 1  # reintentar un cobro podría cobrar dos veces


# ---------- Cortocircuito ----------


async def test_el_circuito_abre_y_con_el_circuito_abierto_falla_rapido_sin_llamar():
    contador = Contador()
    async with cliente(siempre_caida(contador)) as c:
        breaker = crear_breaker("inv", fallos=2, reset_segundos=60)
        for _ in range(2):
            with pytest.raises(DependenciaNoDisponible):
                await llamar_con_resiliencia("ms-inventario", breaker, lambda: c.get("/x"), idempotente=False)
        antes = contador.n
        inicio = time.perf_counter()
        with pytest.raises(DependenciaNoDisponible) as info:
            await llamar_con_resiliencia("ms-inventario", breaker, lambda: c.get("/x"), idempotente=False)
        duracion = time.perf_counter() - inicio
    assert breaker.current_state == "open"
    assert info.value.circuito_abierto and "ms-inventario" in str(info.value)  # el mensaje trae el NOMBRE
    assert contador.n == antes  # con el circuito abierto ni siquiera se intenta la llamada
    assert duracion < 1.0  # contrato: 503 en menos de 1 s con el circuito abierto


async def test_el_circuito_se_cierra_tras_el_reset_sin_esperar_30_segundos():
    estado = {"caido": True}

    def manejador(_req):
        if estado["caido"]:
            raise httpx.ConnectError("x")
        return httpx.Response(200)

    async with cliente(manejador) as c:
        breaker = crear_breaker("inv", fallos=1, reset_segundos=0.05)  # 0,05 s en vez de 30 s
        with pytest.raises(DependenciaNoDisponible):
            await llamar_con_resiliencia("ms-inventario", breaker, lambda: c.get("/x"), idempotente=False)
        assert breaker.current_state == "open"
        await asyncio.sleep(0.08)  # pasó el tiempo de reinicio
        estado["caido"] = False  # la dependencia se recuperó
        r = await llamar_con_resiliencia("ms-inventario", breaker, lambda: c.get("/x"), idempotente=False)
    assert r.status_code == 200 and breaker.current_state == "closed"


async def test_un_404_del_negocio_no_abre_el_circuito():
    async with cliente(lambda _req: httpx.Response(404)) as c:
        breaker = crear_breaker("catalogo", fallos=1)
        for _ in range(3):
            r = await llamar_con_resiliencia("ms-catalogo", breaker, lambda: c.get("/x"), idempotente=True)
            assert r.status_code == 404
    assert breaker.current_state == "closed"


async def test_dependencia_caida_responde_en_menos_de_4_segundos_con_los_tiempos_reales_de_espera():
    contador = Contador()
    async with cliente(siempre_caida(contador)) as c:
        inicio = time.perf_counter()
        with pytest.raises(DependenciaNoDisponible):
            # Parámetros por defecto: 3 intentos con espera exponencial (0,2 s a 1 s) más jitter
            await llamar_con_resiliencia("ms-inventario", crear_breaker("inv", fallos=50), lambda: c.get("/x"),
                                         idempotente=True)
        duracion = time.perf_counter() - inicio
    assert contador.n == 3 and duracion < 4.0, f"tardó {duracion:.2f} s"


# ---------- Mamparo ----------


async def test_el_mamparo_rechaza_cuando_esta_lleno_y_se_libera_al_salir():
    m = Mamparo(1)
    async with m:
        with pytest.raises(SistemaSaturado):
            async with m:
                pass
    async with m:  # al liberar el cupo vuelve a aceptar
        pass


def test_mamparo_lleno_responde_503_con_retry_after():
    app = FastAPI()
    mamparo = Mamparo(1)

    @app.post("/escribir")
    async def escribir():
        try:
            async with mamparo:
                return {"ok": True}
        except SistemaSaturado as exc:
            return JSONResponse({"detail": str(exc)}, status_code=503, headers={"Retry-After": "1"})

    cliente_http = TestClient(app)
    assert cliente_http.post("/escribir").status_code == 200  # con cupo, pasa
    asyncio.run(mamparo.__aenter__())  # se ocupa el único cupo
    r = cliente_http.post("/escribir")
    assert r.status_code == 503 and r.headers["Retry-After"] == "1"
