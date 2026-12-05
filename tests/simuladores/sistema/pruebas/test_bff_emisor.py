"""BFF (A05) y el emisor de tokens que reemplaza a Keycloak mientras llega el de A08."""

import httpx
import jwt
import pytest

from pruebas.conftest import AUDIENCIA, EMISOR, Sistema
from simulador.emisor import JwksLocal, LlaveFirma

COMPRA = {"sku": "CAF-001", "unidades": 1, "medio_pago": "pse"}
EMISION_DE_TOKENS = "/realms/mercadoandino/protocol/openid-connect/token"


# ---------- BFF: fichas y catálogo del canal ----------


async def test_ficha_agrega_catalogo_e_inventario_sin_campos_internos(api: dict[str, httpx.AsyncClient]) -> None:
    bff = api["bff-web"]
    bff.headers.pop("Authorization")  # el canal es público: el BFF usa SU token hacia inventario
    ficha = (await bff.get("/bff/v1/fichas/CAF-001")).json()
    assert ficha == {
        "sku": "CAF-001",
        "nombre": "Café Huila 500g",
        "categoria": "bebidas",
        "precio": "38500.00",
        "disponible": 100,
        "degradado": False,
    }
    assert (await bff.get("/bff/v1/fichas/ZZZ-999")).status_code == 404


async def test_ficha_de_producto_sin_stock_registrado_muestra_cero(api: dict[str, httpx.AsyncClient]) -> None:
    await api["ms-catalogo"].post(
        "/api/v1/productos", json={"sku": "NUE-001", "nombre": "Nuevo", "precio": "1000.00", "categoria": "otros"}
    )
    assert (await api["bff-web"].get("/bff/v1/fichas/NUE-001")).json()["disponible"] == 0


async def test_ficha_con_inventario_caido_falla_con_el_nombre_del_servicio(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    sistema.red.caidos.add("ms-inventario")
    r = await api["bff-web"].get("/bff/v1/fichas/CAF-001")
    assert (r.status_code, r.json()["detail"]) == (503, "ms-inventario no disponible")


async def test_catalogo_se_degrada_sin_caerse_si_falla_el_inventario(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    sistema.red.caidos.add("ms-inventario")
    fichas = (await api["bff-web"].get("/bff/v1/catalogo", params={"categoria": "bebidas"})).json()
    assert {f["sku"] for f in fichas} == {"CAF-001", "CHO-001"}
    assert all(f["disponible"] is None and f["degradado"] for f in fichas)
    sistema.red.caidos.discard("ms-inventario")
    fichas = (await api["bff-web"].get("/bff/v1/catalogo")).json()
    assert len(fichas) == 5 and not any(f["degradado"] for f in fichas)
    assert (await api["bff-web"].get("/bff/v1/catalogo", params={"limite": 21})).status_code == 422


async def test_con_inventario_caido_el_circuito_del_bff_se_abre_y_responde_sin_esperar(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    bff = api["bff-web"]
    sistema.red.caidos.add("ms-inventario")
    for _ in range(3):  # breaker_fallos=3 en el sistema de pruebas
        assert (await bff.get("/bff/v1/fichas/CAF-001")).status_code == 503
    llamadas = sistema.red.cuantas("ms-inventario")
    # Abierto: la ficha falla al instante con Retry-After y el catálogo se degrada SIN llamar a inventario
    r = await bff.get("/bff/v1/fichas/CAF-001")
    assert (r.status_code, r.json()["circuito"], r.headers["Retry-After"]) == (503, "abierto", "10")
    assert all(f["degradado"] for f in (await bff.get("/bff/v1/catalogo")).json())
    assert sistema.red.cuantas("ms-inventario") == llamadas  # ni lo intentó
    assert (await bff.get("/diagnostico")).json()["circuitos"]["ms-inventario"] == "open"
    # Inventario vuelve y pasan los 10 s: la llamada de prueba sale bien y el circuito se cierra
    sistema.red.caidos.discard("ms-inventario")
    sistema.reloj.avanzar(10)
    assert (await bff.get("/bff/v1/fichas/CAF-001")).json()["disponible"] == 100
    assert (await bff.get("/diagnostico")).json()["circuitos"]["ms-inventario"] == "closed"


async def test_catalogo_sin_ms_catalogo_si_falla(api: dict[str, httpx.AsyncClient], sistema: Sistema) -> None:
    sistema.red.caidos.add("ms-catalogo")
    assert (await api["bff-web"].get("/bff/v1/catalogo")).status_code == 503
    sistema.red.caidos.discard("ms-catalogo")
    sistema.red.fijas["ms-catalogo"] = httpx.Response(404, json={"detail": "no"})
    assert (await api["bff-web"].get("/bff/v1/catalogo")).status_code == 502
    sistema.red.fijas["ms-inventario"] = httpx.Response(403, json={"detail": "no"})
    sistema.red.fijas.pop("ms-catalogo")
    assert (await api["bff-web"].get("/bff/v1/fichas/CAF-001")).status_code == 502
    sistema.red.fijas["ms-catalogo"] = httpx.Response(401, json={"detail": "no"})
    assert (await api["bff-web"].get("/bff/v1/fichas/CAF-001")).status_code == 502


async def test_catalogo_lee_el_inventario_por_paginas_y_no_una_vez_por_producto(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    # 100 existencias de relleno: la del producto nuevo queda en la SEGUNDA página del listado
    for i in range(100):
        await api["ms-inventario"].post("/api/v1/existencias", json={"sku": f"REL-{i:03d}", "cantidad": 1})
    await api["ms-inventario"].post("/api/v1/existencias", json={"sku": "NUE-001", "cantidad": 7})
    await api["ms-catalogo"].post(
        "/api/v1/productos", json={"sku": "NUE-001", "nombre": "Nuevo", "precio": "1000.00", "categoria": "otros"}
    )
    antes = sistema.red.cuantas("ms-inventario")
    fichas = {f["sku"]: f for f in (await api["bff-web"].get("/bff/v1/catalogo")).json()}
    assert (fichas["NUE-001"]["disponible"], fichas["CAF-001"]["disponible"]) == (7, 100)
    assert sistema.red.cuantas("ms-inventario") - antes == 2  # dos páginas para 6 productos, no 6 llamadas


async def test_catalogo_se_degrada_si_el_inventario_responde_algo_que_no_se_entiende(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    sistema.red.fijas["ms-inventario"] = httpx.Response(200, json=[{"sin_sku": 1}])
    fichas = (await api["bff-web"].get("/bff/v1/catalogo")).json()
    assert len(fichas) == 5 and all(f["degradado"] and f["disponible"] is None for f in fichas)
    sistema.red.fijas["ms-inventario"] = httpx.Response(403, json={"detail": "no"})
    assert all(f["degradado"] for f in (await api["bff-web"].get("/bff/v1/catalogo")).json())
    # Un inventario vacío no es una falla: todo sale con 0 unidades y sin degradar
    sistema.red.fijas["ms-inventario"] = httpx.Response(200, json=[], headers={"X-Total-Count": "0"})
    fichas = (await api["bff-web"].get("/bff/v1/catalogo")).json()
    assert all(f["disponible"] == 0 and not f["degradado"] for f in fichas)


# ---------- BFF: compras (reenvío a pedidos) ----------


async def test_compra_por_el_bff_201_reducida_y_con_la_misma_clave(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    bff = api["bff-web"]
    bff.headers.update(sistema.auth("pedidos:crear pedidos:leer pedidos:cancelar"))  # como ana.cliente
    r = await bff.post("/bff/v1/compras", json=COMPRA, headers={"Idempotency-Key": "k-1"})
    assert r.status_code == 201
    compra = r.json()
    assert set(compra) == {"pedido_id", "total", "estado", "mensaje"}  # sin reserva ni autorización
    assert (compra["estado"], compra["mensaje"], compra["total"]) == ("CONFIRMADO", "Compra confirmada", "38500.00")
    otra = await bff.post("/bff/v1/compras", json=COMPRA, headers={"Idempotency-Key": "k-1"})
    assert otra.json()["pedido_id"] == compra["pedido_id"]  # la clave llegó tal cual a pedidos
    ruta = f"/bff/v1/compras/{compra['pedido_id']}"
    assert [c["pedido_id"] for c in (await bff.get("/bff/v1/compras")).json()] == [compra["pedido_id"]]
    assert (await bff.get(ruta)).json()["estado"] == "CONFIRMADO"
    assert (await bff.patch(ruta, json={"nota_entrega": "Casa"})).status_code == 200
    assert (await bff.put(f"{ruta}/cancelacion")).json()["mensaje"] == "Compra cancelada"
    assert (await bff.delete(ruta)).status_code == 204
    assert (await bff.get(ruta)).status_code == 404


async def test_compra_propaga_los_errores_del_negocio(api: dict[str, httpx.AsyncClient]) -> None:
    bff = api["bff-web"]
    sin_stock = await bff.post("/bff/v1/compras", json={**COMPRA, "sku": "QUE-001", "unidades": 50})
    assert sin_stock.status_code == 409 and sin_stock.json()["disponible"] == 20
    caro = await bff.post("/bff/v1/compras", json={**COMPRA, "unidades": 30})
    assert caro.status_code == 402 and caro.json()["estado"] == "RECHAZADA"
    assert (await bff.post("/bff/v1/compras", json={**COMPRA, "medio_pago": "trueque"})).status_code == 422


async def test_compra_no_tapa_el_503_de_pedidos(api: dict[str, httpx.AsyncClient], sistema: Sistema) -> None:
    sistema.red.caidos.add("ms-inventario")
    r = await api["bff-web"].post("/bff/v1/compras", json=COMPRA)
    # pedidos respondió rápido "ms-inventario no disponible": el BFF lo pasa tal cual (no un 502 genérico)
    assert (r.status_code, r.json()["detail"]) == (503, "ms-inventario no disponible")
    assert "Retry-After" in r.headers


async def test_compra_con_pedidos_caido_lento_o_raro(api: dict[str, httpx.AsyncClient], sistema: Sistema) -> None:
    bff = api["bff-web"]
    sistema.red.caidos.add("ms-pedidos")
    assert (await bff.post("/bff/v1/compras", json=COMPRA)).json()["detail"] == "ms-pedidos no disponible"
    sistema.red.caidos.discard("ms-pedidos")
    sistema.red.lentos.add("ms-pedidos")
    assert (await bff.post("/bff/v1/compras", json=COMPRA)).status_code == 504
    sistema.red.lentos.discard("ms-pedidos")
    sistema.red.fijas["ms-pedidos"] = httpx.Response(422, json={"detail": [{"msg": "raro"}]})
    assert (await bff.post("/bff/v1/compras", json=COMPRA)).status_code == 502
    sistema.red.fijas["ms-pedidos"] = httpx.Response(404, text="<html>no</html>")
    assert (await bff.post("/bff/v1/compras", json=COMPRA)).status_code == 502


async def test_compra_sin_token_401_y_sin_ambito_403(sistema: Sistema) -> None:
    async with sistema.cliente("bff-web") as bff:
        sin_token = await bff.post("/bff/v1/compras", json=COMPRA)
        assert sin_token.status_code == 401 and "WWW-Authenticate" in sin_token.headers
        sin_ambito = await bff.post("/bff/v1/compras", json=COMPRA, headers=sistema.auth(""))
        assert sin_ambito.status_code == 403


# ---------- Emisor de tokens (Keycloak simulado) ----------


async def pedir_token(sistema: Sistema, **campos: str) -> httpx.Response:
    async with sistema.cliente("keycloak") as kc:
        return await kc.post(EMISION_DE_TOKENS, data=campos)


async def test_ana_cliente_obtiene_un_token_que_los_servicios_aceptan(sistema: Sistema) -> None:
    r = await pedir_token(
        sistema, grant_type="password", client_id="app-web", username="ana.cliente", password=sistema.claves["ana"]
    )
    assert r.status_code == 200 and r.json()["token_type"] == "Bearer"
    token = r.json()["access_token"]
    datos = jwt.decode(
        token,
        JwksLocal(sistema.llave).get_signing_key_from_jwt(token).key,
        algorithms=["RS256"],
        audience=AUDIENCIA,
        issuer=EMISOR,
    )
    assert datos["preferred_username"] == "ana.cliente" and "pedidos:crear" in datos["scope"].split()
    async with sistema.cliente("bff-web") as bff:
        compra = await bff.post("/bff/v1/compras", json=COMPRA, headers={"Authorization": f"Bearer {token}"})
    assert compra.status_code == 201 and compra.json()["estado"] == "CONFIRMADO"


async def test_pablo_sin_ambito_obtiene_token_pero_no_puede_comprar(sistema: Sistema) -> None:
    r = await pedir_token(
        sistema,
        grant_type="password",
        client_id="app-web",
        username="pablo.sinambito",
        password=sistema.claves["pablo"],
    )
    async with sistema.cliente("bff-web") as bff:
        compra = await bff.post(
            "/bff/v1/compras", json=COMPRA, headers={"Authorization": f"Bearer {r.json()['access_token']}"}
        )
    assert compra.status_code == 403


@pytest.mark.parametrize(
    ("campos", "estado", "error"),
    [
        (
            {"grant_type": "password", "client_id": "app-web", "username": "ana.cliente", "password": "mala"},
            401,
            "invalid_grant",
        ),
        (
            {"grant_type": "password", "client_id": "app-web", "username": "nadie", "password": "x"},
            401,
            "invalid_grant",
        ),
        (
            {"grant_type": "password", "client_id": "otra-app", "username": "ana.cliente", "password": "x"},
            401,
            "invalid_client",
        ),
        (
            {"grant_type": "client_credentials", "client_id": "ms-pedidos", "client_secret": "mala"},
            401,
            "invalid_client",
        ),
        ({"grant_type": "client_credentials", "client_id": "intruso", "client_secret": "x"}, 401, "invalid_client"),
        ({"grant_type": "authorization_code"}, 400, "unsupported_grant_type"),
    ],
    ids=[
        "clave-mala",
        "usuario-inexistente",
        "cliente-web-desconocido",
        "secreto-malo",
        "cliente-inexistente",
        "flujo-no-soportado",
    ],
)
async def test_el_emisor_rechaza_credenciales_malas(
    sistema: Sistema, campos: dict[str, str], estado: int, error: str
) -> None:
    r = await pedir_token(sistema, **campos)
    assert (r.status_code, r.json()["error"]) == (estado, error)


async def test_cuenta_sin_credencial_configurada_queda_deshabilitada() -> None:
    from simulador import emisor

    app = emisor.crear_app(emisor.Configuracion(entorno="test"))  # sin claves: nadie entra
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://keycloak") as kc:
        r = await kc.post(
            EMISION_DE_TOKENS,
            data={"grant_type": "password", "client_id": "app-web", "username": "ana.cliente", "password": ""},
        )
    assert r.status_code == 401


async def test_jwks_y_descubrimiento_publican_solo_la_parte_publica(sistema: Sistema) -> None:
    async with sistema.cliente("keycloak") as kc:
        certs = (await kc.get("/realms/mercadoandino/protocol/openid-connect/certs")).json()
        oidc = (await kc.get("/realms/mercadoandino/.well-known/openid-configuration")).json()
    (llave,) = certs["keys"]
    assert (llave["kty"], llave["alg"], llave["kid"]) == ("RSA", "RS256", sistema.llave.kid)
    assert "d" not in llave and "p" not in llave  # nada de la parte privada
    assert oidc["issuer"] == EMISOR and oidc["jwks_uri"].endswith("/certs")


def test_jwks_local_rechaza_un_kid_desconocido(sistema: Sistema) -> None:
    ajeno = LlaveFirma().firmar({"sub": "x"})
    with pytest.raises(jwt.PyJWKClientError):
        JwksLocal(sistema.llave).get_signing_key_from_jwt(ajeno)
