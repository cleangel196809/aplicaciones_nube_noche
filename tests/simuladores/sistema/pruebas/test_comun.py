"""Lo común a todos los simuladores: configuración, tokens, circuito, llamadas y sondas."""

import logging
import time
from typing import Any

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.types import Message, Receive, Scope, Send

from pruebas.conftest import AUDIENCIA, EMISOR, Reloj, Sistema
from simulador import catalogo
from simulador.comun import (
    ABIERTO,
    CERRADO,
    MEDIO_ABIERTO,
    Circuito,
    CircuitoAbierto,
    ConfiguracionComun,
    Dependencia,
    ErrorHttp,
    RegistroDePeticiones,
    TokenDeServicio,
    llamar,
    segmento,
)

# ---------- Configuración ----------


def test_nivel_log_se_normaliza_y_uno_invalido_impide_arrancar() -> None:
    assert ConfiguracionComun(nivel_log="debug").nivel_log == "DEBUG"
    with pytest.raises(ValidationError):
        ConfiguracionComun(nivel_log="ruidoso")


def test_sin_seguridad_solo_en_local_o_test() -> None:
    assert ConfiguracionComun(entorno="test", seguridad_activa=False).seguridad_activa is False
    with pytest.raises(ValidationError):
        ConfiguracionComun(entorno="prod", seguridad_activa=False)


def test_las_variables_de_entorno_usan_el_prefijo_del_servicio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CATALOGO_PAGINA_TAMANO_MAXIMO", "7")
    monkeypatch.setenv("CATALOGO_ENTORNO", "dev")
    config = catalogo.Configuracion()
    assert (config.pagina_tamano_maximo, config.entorno) == (7, "dev")


# ---------- Circuito ----------


def falla() -> None:
    raise RuntimeError("dependencia caida")


def fallar(circuito: Circuito, veces: int) -> None:
    for _ in range(veces):
        circuito.pedir_paso()
        circuito.fallo()


def test_circuito_se_abre_con_fallos_seguidos_y_un_exito_reinicia_la_cuenta() -> None:
    circuito = Circuito(3, 10, Reloj())
    fallar(circuito, 2)
    circuito.exito()
    fallar(circuito, 2)
    assert circuito.estado == CERRADO  # 2 + 2 no son 3 SEGUIDOS
    fallar(circuito, 1)
    assert circuito.estado == ABIERTO


def test_circuito_abierto_rechaza_al_instante_con_el_tiempo_que_falta() -> None:
    reloj = Reloj()
    circuito = Circuito(1, 10, reloj)
    fallar(circuito, 1)
    reloj.avanzar(4)
    with pytest.raises(CircuitoAbierto) as info:
        circuito.pedir_paso()
    assert info.value.reintentar_en == 6


def test_medio_abierto_deja_una_sola_prueba_y_si_sale_bien_se_cierra() -> None:
    reloj = Reloj()
    circuito = Circuito(1, 10, reloj)
    fallar(circuito, 1)
    reloj.avanzar(10)
    assert circuito.estado == MEDIO_ABIERTO
    circuito.pedir_paso()  # la prueba
    with pytest.raises(CircuitoAbierto):
        circuito.pedir_paso()  # otra mientras la prueba sigue en curso
    circuito.exito()
    assert circuito.estado == CERRADO


def test_si_la_prueba_falla_se_abre_otro_periodo_completo() -> None:
    reloj = Reloj()
    circuito = Circuito(1, 10, reloj)
    fallar(circuito, 1)
    reloj.avanzar(10)
    fallar(circuito, 1)
    reloj.avanzar(9)
    assert circuito.estado == ABIERTO


# ---------- Llamadas a dependencias (CONVENCIONES §6) ----------


async def test_conexion_rechazada_es_503_con_el_nombre_del_servicio(sistema: Sistema) -> None:
    sistema.red.caidos.add("ms-catalogo")
    async with httpx.AsyncClient(transport=sistema.red.para()) as http:
        with pytest.raises(ErrorHttp) as info:
            await llamar(http, Dependencia("ms-catalogo", "http://ms-catalogo/api/v1"), "GET", "/productos")
    assert info.value.estado == 503
    assert info.value.cuerpo["detail"] == "ms-catalogo no disponible"


async def test_sin_respuesta_a_tiempo_es_504(sistema: Sistema) -> None:
    sistema.red.lentos.add("ms-catalogo")
    async with httpx.AsyncClient(transport=sistema.red.para()) as http:
        with pytest.raises(ErrorHttp) as info:
            await llamar(http, Dependencia("ms-catalogo", "http://ms-catalogo/api/v1"), "GET", "/productos")
    assert (info.value.estado, info.value.cuerpo["detail"]) == (504, "ms-catalogo no respondio")


async def test_respuesta_5xx_es_502_salvo_las_que_se_aceptan(sistema: Sistema) -> None:
    sistema.red.fijas["ms-catalogo"] = httpx.Response(500, json={"detail": "boom"})
    dependencia = Dependencia("ms-catalogo", "http://ms-catalogo/api/v1")
    async with httpx.AsyncClient(transport=sistema.red.para()) as http:
        with pytest.raises(ErrorHttp) as info:
            await llamar(http, dependencia, "GET", "/productos")
        assert info.value.estado == 502
        sistema.red.fijas["ms-catalogo"] = httpx.Response(503, json={"detail": "ms-inventario no disponible"})
        respuesta = await llamar(http, dependencia, "GET", "/productos", aceptar_5xx=frozenset({503}))
    assert respuesta.status_code == 503


async def test_con_el_circuito_abierto_ni_se_intenta_la_llamada(sistema: Sistema) -> None:
    sistema.red.caidos.add("ms-inventario")
    dependencia = Dependencia("ms-inventario", "http://ms-inventario/api/v1", Circuito(2, 10, Reloj()))
    async with httpx.AsyncClient(transport=sistema.red.para()) as http:
        for _ in range(2):
            with pytest.raises(ErrorHttp):
                await llamar(http, dependencia, "GET", "/existencias/CAF-001")
        with pytest.raises(ErrorHttp) as info:
            await llamar(http, dependencia, "GET", "/existencias/CAF-001")
    assert info.value.cuerpo == {"detail": "ms-inventario no disponible", "circuito": "abierto"}
    assert info.value.cabeceras["Retry-After"] == "10"
    assert sistema.red.cuantas("ms-inventario") == 2  # la tercera no salió a la red


def test_segmento_no_deja_que_un_valor_cambie_la_ruta() -> None:
    assert segmento("../admin?x=1") == "..%2Fadmin%3Fx%3D1"


# ---------- Token de servicio (client_credentials) ----------

URL_TOKEN = f"{EMISOR}/protocol/openid-connect/token"


async def test_token_de_servicio_se_reutiliza_hasta_poco_antes_de_vencer(sistema: Sistema) -> None:
    reloj = Reloj()
    tokens = TokenDeServicio(URL_TOKEN, "ms-pedidos", sistema.claves["pedidos"], reloj)
    async with httpx.AsyncClient(transport=sistema.red.para()) as http:
        primero = await tokens.obtener(http)
        assert await tokens.obtener(http) == primero
        assert sistema.red.cuantas("keycloak") == 1  # el segundo salió de la caché
        reloj.avanzar(300)  # ya venció: pide otro
        await tokens.obtener(http)
    assert sistema.red.cuantas("keycloak") == 2
    datos = jwt.decode(primero, options={"verify_signature": False})
    assert datos["azp"] == "ms-pedidos" and "inventario:reservar" in datos["scope"]


async def test_token_de_servicio_sin_keycloak_es_503_y_con_secreto_malo_502(sistema: Sistema) -> None:
    async with httpx.AsyncClient(transport=sistema.red.para()) as http:
        with pytest.raises(ErrorHttp) as malo:
            await TokenDeServicio(URL_TOKEN, "ms-pedidos", "no-es-el-secreto").obtener(http)
        sistema.red.caidos.add("keycloak")
        with pytest.raises(ErrorHttp) as caido:
            await TokenDeServicio(URL_TOKEN, "ms-pedidos", sistema.claves["pedidos"]).obtener(http)
    assert (malo.value.estado, caido.value.estado) == (502, 503)


# ---------- Seguridad en una ruta protegida (POST /api/v1/productos) ----------

NUEVO = {"sku": "NUE-001", "nombre": "Bocadillo", "precio": "2500.00", "categoria": "dulces"}


async def test_sin_token_401_con_www_authenticate(sistema: Sistema) -> None:
    async with sistema.cliente("ms-catalogo") as cliente:
        r = await cliente.post("/api/v1/productos", json=NUEVO)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"].startswith("Bearer")


@pytest.mark.parametrize(
    "cambios",
    [{"aud": "otra-api"}, {"iss": "http://intruso/realms/x"}, {"exp": int(time.time()) - 10}],
    ids=["audiencia", "emisor", "vencido"],
)
async def test_token_que_no_es_para_nosotros_es_401(sistema: Sistema, cambios: dict[str, Any]) -> None:
    async with sistema.cliente("ms-catalogo") as cliente:
        token = sistema.token(**cambios)
        r = await cliente.post("/api/v1/productos", json=NUEVO, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401
    assert 'error="invalid_token"' in r.headers["WWW-Authenticate"]


async def test_tokens_hs256_alg_none_o_de_otra_llave_se_rechazan(sistema: Sistema) -> None:
    ahora = int(time.time())
    carga = {"iss": EMISOR, "aud": AUDIENCIA, "sub": "x", "scope": "catalogo:escribir", "iat": ahora, "exp": ahora + 60}
    falsos = [
        jwt.encode(carga, "una-clave-compartida-de-32-bytes!!", algorithm="HS256", headers={"kid": sistema.llave.kid}),
        jwt.encode(carga, "", algorithm="none", headers={"kid": sistema.llave.kid}),
        "esto-no-es-un-jwt",
    ]
    async with sistema.cliente("ms-catalogo") as cliente:
        for token in falsos:
            r = await cliente.post("/api/v1/productos", json=NUEVO, headers={"Authorization": f"Bearer {token}"})
            assert r.status_code == 401


async def test_token_valido_sin_el_ambito_es_403(sistema: Sistema) -> None:
    async with sistema.cliente("ms-catalogo") as cliente:
        r = await cliente.post("/api/v1/productos", json=NUEVO, headers=sistema.auth("catalogo:eliminar"))
    assert r.status_code == 403
    assert r.json()["detail"] == "Se requiere el ambito catalogo:escribir"
    assert 'error="insufficient_scope"' in r.headers["WWW-Authenticate"]


async def test_sin_jwks_alcanzable_es_503_y_no_401() -> None:
    # PyJWKClient de verdad contra un puerto donde nadie escucha: "keycloak no disponible"
    config = catalogo.Configuracion(entorno="test", jwks_url="http://127.0.0.1:9/certs")
    app = catalogo.crear_app(config)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://ms-catalogo") as cliente:
        r = await cliente.post("/api/v1/productos", json=NUEVO, headers={"Authorization": "Bearer a.b.c"})
    assert r.status_code == 401  # a.b.c ni siquiera se puede leer: 401 sin tocar la red
    token = jwt.encode({"sub": "x"}, "k" * 32, algorithm="HS256", headers={"kid": "k1"})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://ms-catalogo") as cliente:
        r = await cliente.post("/api/v1/productos", json=NUEVO, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 503
    assert r.json()["detail"] == "keycloak no disponible"


async def test_con_seguridad_apagada_en_test_no_pide_token() -> None:
    app = catalogo.crear_app(catalogo.Configuracion(entorno="test", seguridad_activa=False))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://ms-catalogo") as cliente:
        r = await cliente.post("/api/v1/productos", json=NUEVO)
    assert r.status_code == 201


# ---------- Sondas, diagnóstico y ciclo de vida ----------


def test_sondas_diagnostico_y_ciclo_de_vida(capsys: pytest.CaptureFixture[str]) -> None:
    app = catalogo.crear_app(catalogo.Configuracion(entorno="test", docs_habilitada=False))
    with TestClient(app) as cliente:  # el "with" corre el arranque y el apagado
        assert cliente.get("/health").json() == {"estado": "activo", "servicio": "ms-catalogo"}
        assert cliente.get("/health/live").json()["estado"] == "vivo"
        assert cliente.get("/health/ready").json()["estado"] == "listo"
        diagnostico = cliente.get("/diagnostico").json()
        assert diagnostico["entorno"] == "test" and diagnostico["simulador"] is True
        assert "jwks_url" not in diagnostico  # sin configuración sensible
        assert cliente.get("/docs").status_code == 404  # docs apagadas
        assert cliente.get("/openapi.json").status_code == 200  # el contrato siempre se publica
        cliente.get("/api/v1/productos")
    salida = capsys.readouterr().out
    assert '"evento": "arranque"' in salida and '"evento": "apagado"' in salida
    assert '"ruta": "/api/v1/productos"' in salida and '"duracion_ms"' in salida
    assert '"ruta": "/health' not in salida  # las sondas no llenan el registro


# ---------- Registro de peticiones ----------


async def test_el_registro_anota_500_si_la_app_revienta_antes_de_responder(caplog: pytest.LogCaptureFixture) -> None:
    async def app_que_falla(scope: Scope, receive: Receive, send: Send) -> None:
        raise RuntimeError("se cayó antes de responder")

    async def recibir() -> Message:
        return {"type": "http.request", "body": b""}

    async def enviar(mensaje: Message) -> None:
        raise AssertionError("no debía llegar a responder")

    middleware = RegistroDePeticiones(app_que_falla, servicio="prueba")
    with caplog.at_level(logging.INFO, logger="simulador"), pytest.raises(RuntimeError):
        await middleware({"type": "http", "path": "/api/v1/x", "method": "GET"}, recibir, enviar)
    assert '"ruta": "/api/v1/x", "estado": 500' in caplog.text


def test_el_openapi_documenta_el_400_de_un_cuerpo_que_no_se_puede_leer() -> None:
    # Lo encontró Schemathesis (ST103): FastAPI responde 400 con bytes que no son JSON y no lo documentaba
    app = catalogo.crear_app(catalogo.Configuracion(entorno="test"))
    esquema = app.openapi()
    assert "400" in esquema["paths"]["/api/v1/productos"]["post"]["responses"]
    assert "400" not in esquema["paths"]["/api/v1/productos"]["get"]["responses"]  # sin cuerpo, sin 400
    assert app.openapi() is esquema  # se arma una sola vez
    cuerpo_roto = TestClient(app).post(
        "/api/v1/productos", content=b"\xff", headers={"Content-Type": "application/json"}
    )
    assert cuerpo_roto.status_code in (400, 401)  # 401 si la seguridad mira primero: ambos documentados
