"""Pagos (A03) y la saga de pedidos (A04): los cuatro caminos de compensación y el circuito."""

import time

import httpx
import pytest

from pruebas.conftest import Sistema

COMPRA = {"sku": "CAF-001", "unidades": 2, "medio_pago": "tarjeta"}


async def disponible(api: dict[str, httpx.AsyncClient], sku: str = "CAF-001") -> int:
    return int((await api["ms-inventario"].get(f"/api/v1/existencias/{sku}")).json()["disponible"])


# ---------- Pagos ----------


async def test_pago_con_reserva_solo_pregunta_el_precio(api: dict[str, httpx.AsyncClient], sistema: Sistema) -> None:
    r = await api["ms-pagos"].post("/api/v1/autorizaciones", json={**COMPRA, "reserva_id": "r-1"})
    assert r.status_code == 201
    assert r.json()["total"] == "77000.00" and r.json()["estado"] == "AUTORIZADA"
    assert sistema.red.cuantas("ms-inventario") == 0  # con reserva_id no consulta el disponible


async def test_pago_sin_reserva_revisa_el_disponible_y_da_409(api: dict[str, httpx.AsyncClient]) -> None:
    r = await api["ms-pagos"].post("/api/v1/autorizaciones", json={**COMPRA, "sku": "QUE-001", "unidades": 21})
    assert r.status_code == 409 and r.json()["disponible"] == 20
    ok = await api["ms-pagos"].post("/api/v1/autorizaciones", json={**COMPRA, "sku": "QUE-001", "unidades": 20})
    assert ok.status_code == 201


async def test_pago_que_supera_el_monto_maximo_es_402(api: dict[str, httpx.AsyncClient]) -> None:
    r = await api["ms-pagos"].post("/api/v1/autorizaciones", json={**COMPRA, "unidades": 26, "reserva_id": "r"})
    assert r.status_code == 402  # 26 × 38 500 = 1 001 000 > 1 000 000
    assert r.json() == {"detail": "Pago rechazado", "estado": "RECHAZADA"}


async def test_pago_idempotente_misma_clave_misma_autorizacion(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    cabecera = {"Idempotency-Key": "compra-123"}
    primero = await api["ms-pagos"].post("/api/v1/autorizaciones", json={**COMPRA, "reserva_id": "r"}, headers=cabecera)
    llamadas = sistema.red.cuantas("ms-catalogo")
    segundo = await api["ms-pagos"].post("/api/v1/autorizaciones", json={**COMPRA, "reserva_id": "r"}, headers=cabecera)
    assert segundo.status_code == 201 and segundo.json() == primero.json()
    assert sistema.red.cuantas("ms-catalogo") == llamadas  # el reintento no repitió nada


async def test_pago_traduce_fallas_de_sus_dependencias(api: dict[str, httpx.AsyncClient], sistema: Sistema) -> None:
    pagos = api["ms-pagos"]
    assert (await pagos.post("/api/v1/autorizaciones", json={**COMPRA, "sku": "ZZZ-999"})).status_code == 404
    sistema.red.lentos.add("ms-inventario")
    r = await pagos.post("/api/v1/autorizaciones", json=COMPRA)
    assert (r.status_code, r.json()["detail"]) == (504, "ms-inventario no respondio")
    sistema.red.caidos.add("ms-catalogo")
    r = await pagos.post("/api/v1/autorizaciones", json={**COMPRA, "reserva_id": "r"})
    assert (r.status_code, r.json()["detail"]) == (503, "ms-catalogo no disponible")


async def test_pago_se_lista_consulta_anula_dos_veces_y_guarda_eventos(api: dict[str, httpx.AsyncClient]) -> None:
    pagos = api["ms-pagos"]
    autorizacion = (await pagos.post("/api/v1/autorizaciones", json={**COMPRA, "reserva_id": "r"})).json()
    ruta = f"/api/v1/autorizaciones/{autorizacion['autorizacion_id']}"
    assert (await pagos.get("/api/v1/autorizaciones")).headers["X-Total-Count"] == "1"
    assert (await pagos.get(ruta)).json()["estado"] == "AUTORIZADA"
    for _ in range(2):  # anular es idempotente
        assert (await pagos.put(f"{ruta}/anulacion")).json()["estado"] == "ANULADA"
    assert [e["tipo"] for e in (await pagos.get(f"{ruta}/eventos")).json()] == ["AUTORIZADA", "ANULADA"]
    assert (await pagos.get("/api/v1/autorizaciones/no-existe")).status_code == 404
    assert (await pagos.get("/api/v1/autorizaciones/no-existe/eventos")).status_code == 404


# ---------- Pedidos: la saga ----------


async def test_compra_feliz_confirma_reserva_y_cobra(api: dict[str, httpx.AsyncClient]) -> None:
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json=COMPRA)
    assert r.status_code == 201
    pedido = r.json()
    assert pedido["estado"] == "CONFIRMADO" and pedido["total"] == "77000.00"
    assert pedido["reserva_id"] and pedido["autorizacion_id"]
    assert await disponible(api) == 98
    assert (await api["ms-pedidos"].get(f"/api/v1/pedidos/{pedido['pedido_id']}")).json() == pedido


async def test_reintento_con_la_misma_clave_no_reserva_ni_cobra_otra_vez(api: dict[str, httpx.AsyncClient]) -> None:
    cabecera = {"Idempotency-Key": "pedido-abc"}
    primero = await api["ms-pedidos"].post("/api/v1/pedidos", json=COMPRA, headers=cabecera)
    segundo = await api["ms-pedidos"].post("/api/v1/pedidos", json=COMPRA, headers=cabecera)
    assert segundo.json()["pedido_id"] == primero.json()["pedido_id"]
    assert await disponible(api) == 98  # una sola reserva


async def test_compensacion_1_producto_inexistente_libera_la_reserva(api: dict[str, httpx.AsyncClient]) -> None:
    # Hay stock de NUE-001 en inventario, pero catálogo no lo conoce: se reservó y hay que soltar
    await api["ms-inventario"].post("/api/v1/existencias", json={"sku": "NUE-001", "cantidad": 5})
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json={**COMPRA, "sku": "NUE-001"})
    assert (r.status_code, r.json()["detail"]) == (404, "No existe el producto con SKU NUE-001")
    assert await disponible(api, "NUE-001") == 5  # sin reserva huérfana


async def test_compensacion_2_pago_rechazado_libera_y_deja_el_pedido_anulado(api: dict[str, httpx.AsyncClient]) -> None:
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json={**COMPRA, "unidades": 26})
    assert r.status_code == 402
    assert r.json()["estado"] == "RECHAZADA" and r.json()["pedido_id"]
    assert await disponible(api) == 100
    anulado = (await api["ms-pedidos"].get(f"/api/v1/pedidos/{r.json()['pedido_id']}")).json()
    assert anulado["estado"] == "ANULADO"


async def test_compensacion_3_pagos_caido_libera_la_reserva(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    sistema.red.caidos.add("ms-pagos")
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json=COMPRA)
    assert (r.status_code, r.json()["detail"]) == (503, "ms-pagos no disponible")
    assert await disponible(api) == 100


async def test_compensacion_4_sin_stock_nada_que_compensar(api: dict[str, httpx.AsyncClient], sistema: Sistema) -> None:
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json={**COMPRA, "sku": "QUE-001", "unidades": 99})
    assert r.status_code == 409
    assert r.json() == {
        "detail": "Stock insuficiente para QUE-001",
        "sku": "QUE-001",
        "solicitado": 99,
        "disponible": 20,
    }
    assert sistema.red.cuantas("ms-pagos") == 0  # nunca llegó a cobrar
    assert sistema.red.cuantas("ms-inventario", "DELETE") == 0


async def test_si_la_compensacion_falla_queda_registrada(
    api: dict[str, httpx.AsyncClient], sistema: Sistema, caplog: pytest.LogCaptureFixture
) -> None:
    sistema.red.cortes.add(("ms-inventario", "DELETE"))
    sistema.red.caidos.add("ms-pagos")
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json=COMPRA)
    assert r.status_code == 503
    assert '"evento": "ReservaHuerfana"' in caplog.text  # no se esconde: alguien debe revisarla


async def test_si_quedan_pocas_unidades_queda_un_aviso_de_stock_bajo(
    api: dict[str, httpx.AsyncClient], caplog: pytest.LogCaptureFixture
) -> None:
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json={**COMPRA, "sku": "QUE-001", "unidades": 16})
    assert r.status_code == 201  # QUE-001 tiene 20: quedan 4, menos que el umbral de 5
    assert '"evento": "StockBajo", "sku": "QUE-001", "disponible": 4' in caplog.text


async def test_reserva_201_sin_los_campos_acordados_es_502_y_no_500(
    api: dict[str, httpx.AsyncClient], sistema: Sistema, caplog: pytest.LogCaptureFixture
) -> None:
    # Lo que pasaría si inventario renombra `disponible` a `stock` sin avisar (el contrato Pact lo frena antes)
    sistema.red.fijas["ms-inventario"] = httpx.Response(201, json={"reserva_id": "r-1", "stock": 3})
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json=COMPRA)
    assert (r.status_code, r.json()["detail"]) == (502, "ms-inventario respondio mal")
    assert '"evento": "RespuestaFueraDeContrato"' in caplog.text


async def test_sku_que_no_existe_en_ningun_lado_es_404_del_catalogo(api: dict[str, httpx.AsyncClient]) -> None:
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json={**COMPRA, "sku": "ZZZ-999"})
    assert (r.status_code, r.json()["detail"]) == (404, "No existe el producto con SKU ZZZ-999")


async def test_respuestas_raras_de_las_dependencias_son_502(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    sistema.red.fijas["ms-pagos"] = httpx.Response(200, json={})  # 200 donde se esperaba 201
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json=COMPRA)
    assert (r.status_code, r.json()["detail"]) == (502, "ms-pagos respondio mal")
    sistema.red.fijas["ms-inventario"] = httpx.Response(200, json={})
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json=COMPRA)
    assert (r.status_code, r.json()["detail"]) == (502, "ms-inventario respondio mal")
    sistema.red.fijas["ms-catalogo"] = httpx.Response(204)
    r = await api["ms-pedidos"].post("/api/v1/pedidos", json=COMPRA)
    assert r.status_code == 502


# ---------- Verificación 10: inventario sin réplicas ----------


async def test_inventario_caido_503_rapido_circuito_abierto_y_recuperacion(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    pedidos = api["ms-pedidos"]
    sistema.red.caidos.add("ms-inventario")
    for _ in range(3):  # breaker_fallos=3 en el sistema de pruebas
        r = await pedidos.post("/api/v1/pedidos", json=COMPRA)
        assert (r.status_code, r.json()["detail"]) == (503, "ms-inventario no disponible")
    intentos = sistema.red.cuantas("ms-inventario")
    inicio = time.perf_counter()
    r = await pedidos.post("/api/v1/pedidos", json=COMPRA)
    assert time.perf_counter() - inicio < 1.0
    assert r.status_code == 503 and r.json()["circuito"] == "abierto" and r.headers["Retry-After"] == "10"
    assert sistema.red.cuantas("ms-inventario") == intentos  # ni lo intentó
    assert (await pedidos.get("/diagnostico")).json()["circuitos"]["ms-inventario"] == "open"
    assert (await pedidos.get("/health/ready")).status_code == 200  # sigue listo: responde 503 rápido
    # Vuelve inventario y pasan los 10 s: la llamada de prueba sale bien y el circuito se cierra
    sistema.red.caidos.discard("ms-inventario")
    sistema.reloj.avanzar(10)
    assert (await pedidos.post("/api/v1/pedidos", json=COMPRA)).status_code == 201
    assert (await pedidos.get("/diagnostico")).json()["circuitos"]["ms-inventario"] == "closed"


async def test_diagnostico_de_inventario_dice_que_replica_atendio(
    api: dict[str, httpx.AsyncClient], sistema: Sistema
) -> None:
    assert (await api["ms-pedidos"].get("/api/v1/diagnostico/inventario")).json()["puerto"] == 8002
    sistema.red.fijas["ms-inventario"] = httpx.Response(404, json={"detail": "x"})
    assert (await api["ms-pedidos"].get("/api/v1/diagnostico/inventario")).status_code == 502


# ---------- Pedidos: consultar, modificar, cancelar ----------


async def test_pedidos_listar_modificar_cancelar_y_borrar(api: dict[str, httpx.AsyncClient], sistema: Sistema) -> None:
    pedidos = api["ms-pedidos"]
    pedido = (await pedidos.post("/api/v1/pedidos", json=COMPRA)).json()
    ruta = f"/api/v1/pedidos/{pedido['pedido_id']}"
    assert (await pedidos.get("/api/v1/pedidos", params={"estado": "CONFIRMADO"})).headers["X-Total-Count"] == "1"
    assert (await pedidos.patch(ruta, json={"nota_entrega": "Portería"})).json()["nota_entrega"] == "Portería"
    cancelado = (await pedidos.put(f"{ruta}/cancelacion")).json()
    assert cancelado["estado"] == "CANCELADO"
    assert await disponible(api) == 100  # la reserva volvió
    anulada = await api["ms-pagos"].get(f"/api/v1/autorizaciones/{pedido['autorizacion_id']}")
    assert anulada.json()["estado"] == "ANULADA"  # y el pago se anuló
    assert (await pedidos.put(f"{ruta}/cancelacion")).json()["estado"] == "CANCELADO"  # idempotente
    assert (await pedidos.patch(ruta, json={"nota_entrega": "x"})).status_code == 409
    assert (await pedidos.delete(ruta)).status_code == 204
    assert (await pedidos.get(ruta)).status_code == 404
    # Cancelar con pagos caído: el pedido se cancela y la anulación queda pendiente en el registro
    otro = (await pedidos.post("/api/v1/pedidos", json=COMPRA)).json()
    sistema.red.caidos.add("ms-pagos")
    r = await pedidos.put(f"/api/v1/pedidos/{otro['pedido_id']}/cancelacion")
    assert r.json()["estado"] == "CANCELADO"
