"""Valores límite (Parcial 3, F3).

Se prueba JUSTO en el borde, justo afuera y los casos degenerados que pide la ficha:
SLO = 100 %, MTBF = 0, MTTR = 0, una réplica, el máximo de réplicas y los topes nuevos que
evitan que un número gigante (o "nan") termine en un 500 en vez de un 422.
"""

import pytest

from tests.conftest import cuerpo_escenario

URL = "/api/v1"


def test_slo_100_por_ciento_no_deja_presupuesto(api):
    # SLO 100 % = no se permite fallar ni un minuto: el presupuesto es exactamente 0
    r = api.post(f"{URL}/presupuesto-error", json={"slo": 1.0, "minutos_mes": 43_200})
    assert r.status_code == 200
    assert r.json()["presupuesto_fraccion"] == 0
    assert r.json()["presupuesto_minutos"] == 0


def test_escenario_con_slo_100_solo_cumple_si_nada_falla(api):
    perfecto = cuerpo_escenario(nombre="perfecto", slo=1.0)
    for servicio in perfecto["servicios"]:
        servicio["disponibilidad"] = 1.0
    r = api.post(f"{URL}/escenarios", json=perfecto)
    assert r.status_code == 201
    assert r.json()["presupuesto_minutos"] == 0
    assert r.json()["cumple_slo"] is True
    # Basta un servicio al 99,999 % para no cumplir: con SLO 100 % no hay margen
    casi = cuerpo_escenario(nombre="casi", slo=1.0)
    casi["servicios"][0]["disponibilidad"] = 0.99999
    assert api.post(f"{URL}/escenarios", json=casi).json()["cumple_slo"] is False


@pytest.mark.parametrize("mtbf", [0, -1])
def test_mtbf_cero_o_negativo_es_422(api, mtbf):
    # MTBF 0 no tiene sentido (fallaría todo el tiempo y MTBF/n daría 0 horas entre fallas)
    r = api.post(f"{URL}/mtbf/serie", json={"mtbf_individual_horas": mtbf, "servicios": 3})
    assert r.status_code == 422
    r = api.get(f"{URL}/disponibilidad/mttr", params={"mtbf_horas": mtbf, "mttr_horas": 1})
    assert r.status_code == 422


def test_mttr_cero_da_disponibilidad_perfecta(api):
    # Si reparar no tarda nada, el servicio nunca se ve caído: MTBF/(MTBF+0) = 1
    r = api.get(f"{URL}/disponibilidad/mttr", params={"mtbf_horas": 720, "mttr_horas": 0})
    assert r.status_code == 200
    assert r.json()["disponibilidad"] == 1.0


@pytest.mark.parametrize(("replicas", "codigo"), [(0, 422), (1, 200), (100, 200), (101, 422)])
def test_bordes_de_replicas(api, replicas, codigo):
    r = api.post(f"{URL}/disponibilidad/paralelo", json={"disponibilidad": 0.99, "replicas": replicas})
    assert r.status_code == codigo


def test_una_replica_deja_la_misma_disponibilidad(api):
    r = api.post(f"{URL}/disponibilidad/paralelo", json={"disponibilidad": 0.99, "replicas": 1})
    assert r.json()["disponibilidad_total"] == pytest.approx(0.99)


@pytest.mark.parametrize(("minutos", "codigo"), [(0, 422), (1, 200), (44_640, 200), (44_641, 422), (10**30, 422)])
def test_bordes_de_minutos_mes(api, minutos, codigo):
    # 44 640 = 31 días. Antes un entero gigante llegaba a la fórmula y respondía 500
    r = api.post(f"{URL}/presupuesto-error", json={"slo": 0.995, "minutos_mes": minutos})
    assert r.status_code == codigo


@pytest.mark.parametrize("valor", ["nan", "inf", "-inf"])
def test_mttr_rechaza_nan_e_infinito(api, valor):
    # Antes "nan" pasaba la validación y el JSON de respuesta no se podía armar (500)
    r = api.get(f"{URL}/disponibilidad/mttr", params={"mtbf_horas": 720, "mttr_horas": valor})
    assert r.status_code == 422


@pytest.mark.parametrize("valor", [0, -0.5, 1.000001])
def test_disponibilidad_fuera_de_0_1_es_422(api, valor):
    r = api.post(f"{URL}/disponibilidad/paralelo", json={"disponibilidad": valor, "replicas": 2})
    assert r.status_code == 422


def test_latencias_en_el_tope_no_desbordan(api):
    # 1000 latencias de 1 hora: el tope evita que la suma llegue a infinito
    cuerpo = {"latencias_ms": [3_600_000] * 1000, "estrategia": "secuencial"}
    r = api.post(f"{URL}/latencia/compuesta", json=cuerpo)
    assert r.status_code == 200
    assert r.json()["total_ms"] == 3_600_000_000
    r = api.post(f"{URL}/latencia/compuesta", json={"latencias_ms": [3_600_001], "estrategia": "secuencial"})
    assert r.status_code == 422


def test_cola_larga_en_el_borde_no_divide_entre_cero(api):
    # El percentil más cercano a 1 que existe en un float, con UNA llamada: 1/(1-p) es enorme pero finito
    r = api.post(f"{URL}/latencia/cola-larga", json={"llamadas": 1, "percentil": 0.9999999999999999})
    assert r.status_code == 200
    assert r.json()["una_de_cada"] > 1e15
    assert api.post(f"{URL}/latencia/cola-larga", json={"llamadas": 10_001}).status_code == 422


@pytest.mark.parametrize(("escenario_id", "codigo"), [(0, 422), (2_147_483_647, 404), (2_147_483_648, 422)])
def test_id_fuera_del_rango_de_la_base_es_422(api, escenario_id, codigo):
    # El id es INTEGER de 32 bits en PostgreSQL: uno más grande no puede existir
    assert api.get(f"{URL}/escenarios/{escenario_id}").status_code == codigo
