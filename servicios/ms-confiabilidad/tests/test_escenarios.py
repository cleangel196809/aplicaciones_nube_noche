"""Pruebas del CRUD de escenarios (criterio D1): rutas, códigos y cálculo con réplicas."""

import pytest

from tests.conftest import cuerpo_escenario

URL = "/api/v1/escenarios"


def test_crear_devuelve_201_location_y_resultado_calculado(api):
    r = api.post(URL, json=cuerpo_escenario())
    assert r.status_code == 201
    assert r.headers["Location"] == f"{URL}/1"
    datos = r.json()
    # Vector del Parcial 1: cinco servicios al 99,9 % dan 0.995009990005 y ~215,57 min/mes
    assert datos["disponibilidad_total"] == pytest.approx(0.995009990005, abs=1e-6)
    assert datos["indisponibilidad_minutos_mes"] == pytest.approx(215.57, abs=0.01)
    assert datos["presupuesto_minutos"] == pytest.approx(216.0, abs=0.01)  # (1-0,995) x 43 200
    assert datos["cumple_slo"] is True


def test_dos_replicas_en_pagos_cambian_el_resultado(api):
    cuerpo = cuerpo_escenario(nombre="pagos-x2")
    for s in cuerpo["servicios"]:
        if s["nombre"] == "ms-pagos":
            s["replicas"] = 2  # A efectiva de pagos = 1-(1-0,999)^2 = 0,999999
    datos = api.post(URL, json=cuerpo).json()
    efectiva = next(s for s in datos["servicios"] if s["nombre"] == "ms-pagos")["disponibilidad_efectiva"]
    assert efectiva == pytest.approx(0.999999, abs=1e-9)
    # La indisponibilidad baja de ~215,57 a ~172,58 min/mes: el cambio es verificable
    assert datos["indisponibilidad_minutos_mes"] == pytest.approx(172.58, abs=0.01)


def test_nombre_repetido_responde_409(api):
    assert api.post(URL, json=cuerpo_escenario()).status_code == 201
    r = api.post(URL, json=cuerpo_escenario())
    assert r.status_code == 409
    # Parcial 3: el 409 trae CONTENIDO útil (qué nombre chocó), no solo el código
    assert r.json()["detail"] == "Ya existe un escenario con el nombre 'cadena-compra'"
    assert r.headers["content-type"] == "application/json"


@pytest.mark.parametrize(
    "cuerpo",
    [
        cuerpo_escenario() | {"servicios": []},  # cadena vacía
        cuerpo_escenario() | {"slo": 1.5},  # slo fuera de (0, 1]
        cuerpo_escenario() | {"nombre": ""},  # nombre vacío
        cuerpo_escenario() | {"servicios": [{"nombre": "a", "disponibilidad": 0.9, "replicas": 0}]},  # 0 réplicas
        cuerpo_escenario() | {"servicios": [{"nombre": "a", "disponibilidad": 0.9}] * 2},  # nombres repetidos
    ],
)
def test_cuerpos_invalidos_responden_422(api, cuerpo):
    assert api.post(URL, json=cuerpo).status_code == 422


def test_listar_pagina_y_entrega_x_total_count(api):
    for i in range(3):
        api.post(URL, json=cuerpo_escenario(nombre=f"esc-{i}"))
    r = api.get(URL, params={"limite": 2, "desplazamiento": 1})
    assert r.status_code == 200
    assert r.headers["X-Total-Count"] == "3"  # el total real, no el de la página
    assert [e["nombre"] for e in r.json()] == ["esc-1", "esc-2"]


def test_listar_con_limite_mayor_al_maximo_responde_422(api):
    assert api.get(URL, params={"limite": 51}).status_code == 422  # el tope de la fixture es 50
    assert api.get(URL, params={"limite": 0}).status_code == 422


def test_obtener_existente_y_404_si_no_existe(api):
    api.post(URL, json=cuerpo_escenario())
    assert api.get(f"{URL}/1").json()["nombre"] == "cadena-compra"
    r = api.get(f"{URL}/99")
    assert r.status_code == 404 and "detail" in r.json()


def test_put_reemplaza_y_recalcula(api):
    api.post(URL, json=cuerpo_escenario())
    nuevo = cuerpo_escenario(nombre="renombrado", slo=0.999)
    r = api.put(f"{URL}/1", json=nuevo)
    assert r.status_code == 200
    assert r.json()["nombre"] == "renombrado"
    assert r.json()["cumple_slo"] is False  # 0,99501 < 0,999: ahora el SLO sí se incumple


def test_put_inexistente_404_y_nombre_de_otro_409(api):
    assert api.put(f"{URL}/7", json=cuerpo_escenario()).status_code == 404
    api.post(URL, json=cuerpo_escenario(nombre="uno"))
    api.post(URL, json=cuerpo_escenario(nombre="dos"))
    assert api.put(f"{URL}/2", json=cuerpo_escenario(nombre="uno")).status_code == 409


def test_patch_slo_cambia_cumple_slo(api):
    api.post(URL, json=cuerpo_escenario())
    r = api.patch(f"{URL}/1", json={"slo": 0.9999})
    assert r.status_code == 200
    assert r.json()["slo"] == 0.9999 and r.json()["cumple_slo"] is False
    # Cambio en vivo típico: bajar el SLO y ver que vuelve a cumplirse
    assert api.patch(f"{URL}/1", json={"slo": 0.99}).json()["cumple_slo"] is True


def test_patch_replicas_por_nombre_de_servicio(api):
    api.post(URL, json=cuerpo_escenario())
    r = api.patch(f"{URL}/1", json={"replicas": {"ms-pagos": 3}})
    assert r.status_code == 200
    pagos = next(s for s in r.json()["servicios"] if s["nombre"] == "ms-pagos")
    assert pagos["replicas"] == 3
    assert r.json()["indisponibilidad_minutos_mes"] < 215.57  # mejoró


def test_patch_invalido_responde_422_y_patch_inexistente_404(api):
    api.post(URL, json=cuerpo_escenario())
    assert api.patch(f"{URL}/1", json={}).status_code == 422  # vacío: no cambia nada
    assert api.patch(f"{URL}/1", json={"replicas": {"no-existe": 2}}).status_code == 422
    assert api.patch(f"{URL}/9", json={"slo": 0.9}).status_code == 404


def test_delete_es_fisico_204_y_luego_404(api):
    api.post(URL, json=cuerpo_escenario())
    assert api.delete(f"{URL}/1").status_code == 204
    assert api.get(f"{URL}/1").status_code == 404
    assert api.delete(f"{URL}/1").status_code == 404
    assert api.get(URL).headers["X-Total-Count"] == "0"  # de verdad desapareció


def test_creado_por_sale_del_sub_del_token_no_del_cuerpo(api):
    # Aunque el cliente intente "firmar" el escenario con otro nombre, manda el sub del token
    cuerpo = cuerpo_escenario() | {"creado_por": "otra-persona"}
    assert api.post(URL, json=cuerpo).json()["creado_por"] == "omar.operador"


def test_minutos_mes_propio_y_por_defecto(api):
    por_defecto = api.post(URL, json=cuerpo_escenario(nombre="a")).json()
    propio = api.post(URL, json=cuerpo_escenario(nombre="b", minutos_mes=10_000)).json()
    assert por_defecto["minutos_mes"] == 43_200  # el de Configuracion.minutos_mes_defecto
    assert propio["minutos_mes"] == 10_000
    assert propio["indisponibilidad_minutos_mes"] == pytest.approx(10_000 * (1 - 0.995009990005), abs=0.01)


# ---------- Los cálculos del Parcial 1 siguen funcionando (ahora con token) ----------


def test_calculos_del_parcial1_siguen_vigentes(api):
    r = api.post("/api/v1/disponibilidad/paralelo", json={"disponibilidad": 0.99, "replicas": 2})
    assert r.status_code == 200
    assert r.json()["disponibilidad_total"] == pytest.approx(0.9999, abs=1e-6)
    assert api.get("/api/v1/disponibilidad/mttr", params={"mtbf_horas": 720, "mttr_horas": 1}).status_code == 200
