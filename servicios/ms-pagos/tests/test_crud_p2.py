"""Contrato del Parcial 2: listado filtrado, eventos de auditoría y DELETE 405."""

URL = "/api/v1/autorizaciones"
VALIDA = {"sku": "CAF-001", "unidades": 2, "medio_pago": "tarjeta"}


def crear(c, **cambios) -> dict:
    r = c.post(URL, json={**VALIDA, **cambios})
    assert r.status_code == 201, r.text
    return r.json()


# --- Listado ------------------------------------------------------------------


def test_listado_con_total_y_filtros(cliente_con):
    c = cliente_con()
    a = crear(c)
    crear(c, sku="PAN-001", unidades=1)
    crear(c, sku="PAN-001", unidades=3)
    c.put(f"{URL}/{a['autorizacion_id']}/anulacion")

    r = c.get(URL)
    assert r.status_code == 200
    assert r.headers["X-Total-Count"] == "3"
    assert len(r.json()) == 3

    r = c.get(URL, params={"sku": "PAN-001"})
    assert r.headers["X-Total-Count"] == "2"
    assert {x["sku"] for x in r.json()} == {"PAN-001"}

    r = c.get(URL, params={"estado": "ANULADA"})
    assert r.headers["X-Total-Count"] == "1"
    assert r.json()[0]["autorizacion_id"] == a["autorizacion_id"]


def test_listado_paginado_mas_recientes_primero(cliente_con):
    c = cliente_con()
    ids = [crear(c, unidades=u)["autorizacion_id"] for u in (1, 2, 3)]
    r = c.get(URL, params={"limite": 2, "desplazamiento": 0})
    assert r.headers["X-Total-Count"] == "3"  # el total no depende de la página
    assert [x["autorizacion_id"] for x in r.json()] == [ids[2], ids[1]]
    r = c.get(URL, params={"limite": 2, "desplazamiento": 2})
    assert [x["autorizacion_id"] for x in r.json()] == [ids[0]]


def test_listado_parametros_invalidos_422(cliente_con, monkeypatch):
    monkeypatch.setenv("PAGOS_PAGINA_TAMANO_MAXIMO", "50")
    c = cliente_con()
    assert c.get(URL, params={"limite": 51}).status_code == 422  # supera el máximo configurado
    assert c.get(URL, params={"limite": 0}).status_code == 422
    assert c.get(URL, params={"desplazamiento": -1}).status_code == 422
    assert c.get(URL, params={"estado": "PERDIDA"}).status_code == 422


# --- Eventos de auditoría --------------------------------------------------------


def test_eventos_registran_autorizacion_y_una_sola_anulacion(cliente_con):
    c = cliente_con()
    a = crear(c)
    id_ = a["autorizacion_id"]
    assert c.put(f"{URL}/{id_}/anulacion").status_code == 200
    assert c.put(f"{URL}/{id_}/anulacion").status_code == 200  # segunda vez: mismo estado

    r = c.get(f"{URL}/{id_}/eventos")
    assert r.status_code == 200
    eventos = r.json()
    assert [e["estado"] for e in eventos] == ["AUTORIZADA", "ANULADA"]  # un solo evento ANULADA
    assert all(e["sub"] and e["fecha"] for e in eventos)


def test_eventos_de_autorizacion_inexistente_404(cliente_con):
    assert cliente_con().get(f"{URL}/no-existe/eventos").status_code == 404


def test_reintento_idempotente_no_duplica_eventos(cliente_con):
    c = cliente_con()
    cabecera = {"Idempotency-Key": "k-eventos"}
    a = c.post(URL, json=VALIDA, headers=cabecera).json()
    c.post(URL, json=VALIDA, headers=cabecera)
    eventos = c.get(f"{URL}/{a['autorizacion_id']}/eventos").json()
    assert len(eventos) == 1


# --- DELETE --------------------------------------------------------------------


def test_delete_responde_405_con_allow(cliente_con):
    c = cliente_con()
    id_ = crear(c)["autorizacion_id"]
    r = c.delete(f"{URL}/{id_}")
    assert r.status_code == 405
    assert r.headers["Allow"] == "GET"
    assert "anulacion" in r.json()["detail"]
    assert c.get(f"{URL}/{id_}").status_code == 200  # sigue existiendo


# --- Salud ---------------------------------------------------------------------


def test_health_live_y_ready(cliente_con):
    c = cliente_con()
    assert c.get("/health/live").json()["estado"] == "activo"
    assert c.get("/health/ready").json()["estado"] == "lista"
