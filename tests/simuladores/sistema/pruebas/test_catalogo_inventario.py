"""Servicios core simulados: catálogo (A01) e inventario (A02)."""

import httpx
import pytest

from simulador import inventario

NUEVO = {"sku": "NUE-001", "nombre": "Bocadillo veleño", "precio": "2500.00", "categoria": "dulces"}


# ---------- Catálogo ----------


async def test_catalogo_publico_con_semillas_filtro_y_total(api: dict[str, httpx.AsyncClient]) -> None:
    catalogo = api["ms-catalogo"]
    catalogo.headers.pop("Authorization")  # leer el catálogo no pide token
    r = await catalogo.get("/api/v1/productos")
    assert r.status_code == 200 and r.headers["X-Total-Count"] == "5"
    bebidas = (await catalogo.get("/api/v1/productos", params={"categoria": "bebidas"})).json()
    assert {p["sku"] for p in bebidas} == {"CAF-001", "CHO-001"}
    cafe = (await catalogo.get("/api/v1/productos/CAF-001")).json()
    assert cafe == {
        "sku": "CAF-001",
        "nombre": "Café Huila 500g",
        "precio": "38500.00",
        "categoria": "bebidas",
        "activo": True,
    }
    assert (await catalogo.get("/api/v1/productos/ZZZ-999")).json()["detail"] == "No existe el producto con SKU ZZZ-999"
    assert (await catalogo.get("/api/v1/productos", params={"limite": 101})).status_code == 422


async def test_catalogo_crear_reemplazar_modificar_borrar_y_restaurar(api: dict[str, httpx.AsyncClient]) -> None:
    catalogo = api["ms-catalogo"]
    r = await catalogo.post("/api/v1/productos", json=NUEVO)
    assert r.status_code == 201 and r.headers["Location"] == "/api/v1/productos/NUE-001"
    assert (await catalogo.post("/api/v1/productos", json=NUEVO)).status_code == 409
    reemplazo = {"nombre": "Bocadillo", "precio": "2600.50", "categoria": "dulces"}
    assert (await catalogo.put("/api/v1/productos/NUE-001", json=reemplazo)).json()["precio"] == "2600.50"
    assert (await catalogo.put("/api/v1/productos/NO-HAY", json=reemplazo)).status_code == 404
    parcial = (await catalogo.patch("/api/v1/productos/NUE-001", json={"precio": "2700", "nombre": None})).json()
    assert (parcial["precio"], parcial["nombre"]) == ("2700.00", "Bocadillo")  # null = no cambia
    assert (await catalogo.delete("/api/v1/productos/NUE-001")).status_code == 204
    assert (await catalogo.get("/api/v1/productos/NUE-001")).status_code == 404  # borrado lógico
    assert (await catalogo.post("/api/v1/productos/NUE-001/restauracion")).json()["activo"] is True
    assert (await catalogo.post("/api/v1/productos/NO-HAY/restauracion")).status_code == 404


@pytest.mark.parametrize(
    "cuerpo",
    [
        {**NUEVO, "precio": "0"},
        {**NUEVO, "precio": "1.234"},
        {**NUEVO, "sku": "AB"},
        {**NUEVO, "nombre": True},
    ],
    ids=["precio-cero", "tres-decimales", "sku-corto", "booleano-por-texto"],
)
async def test_catalogo_rechaza_datos_invalidos(api: dict[str, httpx.AsyncClient], cuerpo: dict[str, object]) -> None:
    assert (await api["ms-catalogo"].post("/api/v1/productos", json=cuerpo)).status_code == 422


# ---------- Inventario ----------


async def test_inventario_reserva_descuenta_y_libera_exactamente_esa_reserva(api: dict[str, httpx.AsyncClient]) -> None:
    inv = api["ms-inventario"]
    assert (await inv.get("/api/v1/existencias/CAF-001")).json()["disponible"] == 100
    r = await inv.post("/api/v1/existencias/CAF-001/reservas", json={"unidades": 30})
    assert r.status_code == 201
    reserva = r.json()
    assert (reserva["sku"], reserva["unidades"], reserva["disponible"]) == ("CAF-001", 30, 70)
    otra = (await inv.post("/api/v1/existencias/CAF-001/reservas", json={"unidades": 5})).json()
    listado = (await inv.get("/api/v1/existencias/CAF-001/reservas")).json()
    assert {x["reserva_id"] for x in listado} == {reserva["reserva_id"], otra["reserva_id"]}
    una = await inv.get(f"/api/v1/existencias/CAF-001/reservas/{reserva['reserva_id']}")
    assert una.json()["unidades"] == 30
    assert (await inv.delete(f"/api/v1/existencias/CAF-001/reservas/{reserva['reserva_id']}")).status_code == 204
    existencia = (await inv.get("/api/v1/existencias/CAF-001")).json()
    assert (existencia["reservadas"], existencia["disponible"]) == (5, 95)  # solo se liberaron las 30
    assert (await inv.delete(f"/api/v1/existencias/CAF-001/reservas/{reserva['reserva_id']}")).status_code == 404
    # La reserva de CAF-001 no existe bajo otro SKU
    assert (await inv.get(f"/api/v1/existencias/PAN-001/reservas/{otra['reserva_id']}")).status_code == 404


async def test_inventario_409_trae_las_unidades_reales(api: dict[str, httpx.AsyncClient]) -> None:
    r = await api["ms-inventario"].post("/api/v1/existencias/QUE-001/reservas", json={"unidades": 21})
    assert r.status_code == 409
    assert r.json() == {
        "detail": "Stock insuficiente para QUE-001",
        "sku": "QUE-001",
        "solicitado": 21,
        "disponible": 20,
    }


async def test_inventario_rechaza_unidades_fuera_de_rango_o_de_otro_tipo(api: dict[str, httpx.AsyncClient]) -> None:
    inv = api["ms-inventario"]
    for unidades in (0, 1001, True, "3"):
        r = await inv.post("/api/v1/existencias/CAF-001/reservas", json={"unidades": unidades})
        assert r.status_code == 422, unidades
    assert (await inv.post("/api/v1/existencias/ZZZ-999/reservas", json={"unidades": 1})).status_code == 404


async def test_inventario_alta_cambios_ajustes_y_borrado(api: dict[str, httpx.AsyncClient]) -> None:
    inv = api["ms-inventario"]
    r = await inv.post("/api/v1/existencias", json={"sku": "NUE-001", "cantidad": 10})
    assert r.status_code == 201 and r.json()["bodega"] == "principal"
    assert (await inv.post("/api/v1/existencias", json={"sku": "NUE-001", "cantidad": 1})).status_code == 409
    await inv.post("/api/v1/existencias/NUE-001/reservas", json={"unidades": 4})
    assert (await inv.put("/api/v1/existencias/NUE-001", json={"cantidad": 3})).status_code == 409  # < reservadas
    assert (await inv.put("/api/v1/existencias/NUE-001", json={"cantidad": 12})).json()["disponible"] == 8
    assert (await inv.put("/api/v1/existencias/NO-HAY", json={"cantidad": 1})).status_code == 404
    ajuste = await inv.post("/api/v1/existencias/NUE-001/ajustes", json={"delta": -2, "motivo": "averia"})
    assert ajuste.status_code == 201 and ajuste.json()["cantidad_resultante"] == 10
    assert (
        await inv.post("/api/v1/existencias/NUE-001/ajustes", json={"delta": -50, "motivo": "x"})
    ).status_code == 409
    assert (await inv.post("/api/v1/existencias/NUE-001/ajustes", json={"delta": -7, "motivo": "x"})).status_code == 409
    assert len((await inv.get("/api/v1/existencias/NUE-001/ajustes")).json()) == 1
    assert (await inv.delete("/api/v1/existencias/NUE-001")).status_code == 409  # tiene reservas
    for reserva in (await inv.get("/api/v1/existencias/NUE-001/reservas")).json():
        await inv.delete(f"/api/v1/existencias/NUE-001/reservas/{reserva['reserva_id']}")
    assert (await inv.delete("/api/v1/existencias/NUE-001")).status_code == 204
    assert (await inv.get("/api/v1/existencias/NUE-001")).status_code == 404


async def test_inventario_lista_por_bodega_y_dice_que_replica_atendio(api: dict[str, httpx.AsyncClient]) -> None:
    inv = api["ms-inventario"]
    await inv.post("/api/v1/existencias", json={"sku": "NUE-002", "bodega": "norte", "cantidad": 1})
    r = await inv.get("/api/v1/existencias", params={"bodega": "norte"})
    assert [e["sku"] for e in r.json()] == ["NUE-002"] and r.headers["X-Total-Count"] == "1"
    assert (await inv.get("/api/v1/diagnostico")).json()["puerto"] == 8002


async def test_inventario_leer_pide_token_con_inventario_leer(api: dict[str, httpx.AsyncClient], sistema) -> None:
    inv = api["ms-inventario"]
    r = await inv.get("/api/v1/existencias", headers=sistema.auth("pedidos:crear"))
    assert r.status_code == 403


def test_la_escala_multiplica_solo_las_semillas() -> None:
    app = inventario.crear_app(
        inventario.Configuracion(entorno="test", seguridad_activa=False, escala_existencias=1000)
    )
    from fastapi.testclient import TestClient

    with TestClient(app) as cliente:
        assert cliente.get("/api/v1/existencias/CAF-001").json()["disponible"] == 100_000
