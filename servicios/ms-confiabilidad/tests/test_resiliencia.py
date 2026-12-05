"""Pruebas de salud y resiliencia (criterio D3): readiness real, mamparo y 503 con Retry-After."""

import asyncio

import httpx
import pytest

from app.config import Configuracion
from app.descubrimiento import NOMBRE, construir_registro, desregistrar, registrar
from app.errores import SistemaSaturado
from app.resiliencia import Mamparo
from tests.conftest import cuerpo_escenario

URL = "/api/v1/escenarios"


async def test_mamparo_rechaza_cuando_esta_lleno_y_se_libera():
    m = Mamparo(1)
    async with m:
        with pytest.raises(SistemaSaturado):
            async with m:
                pass
    async with m:  # al liberar el cupo vuelve a aceptar
        pass


async def test_mamparo_se_libera_aunque_la_operacion_falle():
    m = Mamparo(1)
    with pytest.raises(RuntimeError):
        async with m:
            raise RuntimeError("fallo a mitad de la escritura")
    async with m:  # si no se hubiera liberado, esto lanzaría SistemaSaturado
        pass


def test_mamparo_lleno_responde_503_con_retry_after(api):
    mamparo = api.app.state.mamparo
    # Se ocupan los 2 cupos de la fixture, como si hubiera dos escrituras lentas en curso
    asyncio.run(mamparo.__aenter__())
    asyncio.run(mamparo.__aenter__())
    r = api.post(URL, json=cuerpo_escenario())
    assert r.status_code == 503
    assert r.headers["Retry-After"] == "1"
    assert r.json()["detail"] == "Servicio saturado, intente de nuevo"
    # Y las LECTURAS no se ven afectadas: el mamparo solo protege las escrituras
    assert api.get(URL).status_code == 200


def test_mamparo_lleno_tambien_protege_put_y_patch(api):
    api.post(URL, json=cuerpo_escenario())
    mamparo = api.app.state.mamparo
    asyncio.run(mamparo.__aenter__())
    asyncio.run(mamparo.__aenter__())
    assert api.put(f"{URL}/1", json=cuerpo_escenario(nombre="x")).status_code == 503
    assert api.patch(f"{URL}/1", json={"slo": 0.9}).status_code == 503


def test_la_respuesta_503_es_rapida(api):
    """El mamparo falla RÁPIDO: menos de 1 segundo, no deja la petición colgada."""
    import time

    mamparo = api.app.state.mamparo
    asyncio.run(mamparo.__aenter__())
    asyncio.run(mamparo.__aenter__())
    inicio = time.perf_counter()
    assert api.post(URL, json=cuerpo_escenario()).status_code == 503
    assert time.perf_counter() - inicio < 1.0


# ---------- Salud ----------


def test_live_siempre_responde_y_ready_toca_la_base(cliente):
    assert cliente.get("/health/live").json() == {"estado": "activo"}
    assert cliente.get("/health/ready").json() == {"estado": "lista"}


def test_ready_responde_503_si_la_base_falla(cliente):
    class BaseCaida:
        def verificar_base(self):
            raise ConnectionError("la base no responde")

    cliente.app.state.escenarios = BaseCaida()
    assert cliente.get("/health/ready").status_code == 503
    # La de vida NO depende de la base: el proceso sigue vivo aunque no esté listo
    assert cliente.get("/health/live").status_code == 200


# ---------- Registro en Consul ----------


def test_consul_registra_la_comprobacion_de_readiness_no_la_de_vida():
    cfg = Configuracion(consul_url="http://consul:8500", host_anunciado="ms-confiabilidad", puerto_servicio=8005)
    registro = construir_registro(cfg)
    assert registro["Name"] == NOMBRE == "ms-confiabilidad"
    assert registro["ID"] == "ms-confiabilidad-ms-confiabilidad-8005"  # nombre-host-puerto
    assert registro["Check"]["HTTP"] == "http://ms-confiabilidad:8005/health/ready"


async def test_registro_en_consul_con_reintentos_y_baja():
    llamadas = []

    def manejador(req: httpx.Request) -> httpx.Response:
        llamadas.append((req.method, req.url.path))
        # El primer intento falla (Consul aún arrancando); el segundo funciona
        return httpx.Response(500) if len(llamadas) == 1 else httpx.Response(200)

    cfg = Configuracion(consul_url="http://consul:8500")
    async with httpx.AsyncClient(transport=httpx.MockTransport(manejador)) as cliente:
        assert await registrar(cfg, cliente, intentos=3, pausa=0.001) is True
        await desregistrar(cfg, cliente)
    assert llamadas[0] == ("PUT", "/v1/agent/service/register") and len(llamadas) == 3
    assert llamadas[-1][1].startswith("/v1/agent/service/deregister/")


async def test_registro_en_consul_se_rinde_tras_los_intentos():
    def manejador(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("consul caido")

    cfg = Configuracion(consul_url="http://consul:8500")
    async with httpx.AsyncClient(transport=httpx.MockTransport(manejador)) as cliente:
        assert await registrar(cfg, cliente, intentos=2, pausa=0.001) is False  # no revienta la API
