"""Pruebas de propiedades con Hypothesis (Parcial 3, F3).

En vez de tres ejemplos escogidos a mano, Hypothesis genera cientos de entradas y busca un
contraejemplo. La propiedad central de la ficha: MÁS RÉPLICAS NUNCA BAJAN LA DISPONIBILIDAD.

- derandomize=True: los mismos ejemplos en cada corrida (determinista en CI y en la sustentación).
- Las disponibilidades van de 0,000001 a 1. Por debajo de eso (1e-15) la diferencia entre n y n+1
  réplicas es menor que la precisión de un float y la comparación ya no mide la fórmula sino el
  redondeo. Además ningún servicio real está arriba solo el 0,0001 % del tiempo.
"""

import math

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.dominio import calculos

fracciones = st.floats(min_value=1e-6, max_value=1.0, allow_nan=False)
replicas = st.integers(min_value=1, max_value=99)
latencias = st.floats(min_value=0, max_value=3_600_000, allow_nan=False)

PERFIL = settings(max_examples=300, derandomize=True, deadline=None)


@PERFIL
@given(a=fracciones, n=replicas)
def test_mas_replicas_nunca_bajan_la_disponibilidad(a, n):
    assert calculos.disponibilidad_paralelo(a, n + 1) >= calculos.disponibilidad_paralelo(a, n)


@PERFIL
@given(a=fracciones, n=replicas)
def test_con_replicas_sigue_siendo_una_fraccion_y_nunca_peor_que_una_sola(a, n):
    total = calculos.disponibilidad_paralelo(a, n)
    assert 0 < total <= 1
    # Con n=1, 1-(1-a) puede perder el último dígito del float (Hypothesis lo encontró:
    # a=0.14038944855801763 da 0.1403894485580176). Se compara con tolerancia de 1e-12.
    assert total >= a or math.isclose(total, a, rel_tol=1e-12)


@PERFIL
@given(servicios=st.lists(st.tuples(fracciones, replicas), min_size=1, max_size=8), indice=st.integers(0, 7))
def test_sumar_una_replica_a_cualquier_servicio_no_baja_el_escenario(servicios, indice):
    i = indice % len(servicios)
    antes = calculos.evaluar_escenario(servicios, 0.99, 43_200)["disponibilidad_total"]
    a, n = servicios[i]
    con_una_mas = [*servicios[:i], (a, n + 1), *servicios[i + 1 :]]
    despues = calculos.evaluar_escenario(con_una_mas, 0.99, 43_200)["disponibilidad_total"]
    assert despues >= antes


@PERFIL
@given(servicios=st.lists(fracciones, min_size=1, max_size=10), otro=fracciones)
def test_agregar_un_servicio_en_serie_nunca_sube_la_disponibilidad(servicios, otro):
    # Cada eslabón nuevo de la cadena es una oportunidad más de fallar
    assert calculos.disponibilidad_serie([*servicios, otro]) <= calculos.disponibilidad_serie(servicios)


@PERFIL
@given(valores=st.lists(latencias, min_size=1, max_size=50))
def test_concurrente_nunca_tarda_mas_que_secuencial(valores):
    assert calculos.latencia_compuesta(valores, "concurrente") <= calculos.latencia_compuesta(valores, "secuencial")


# La misma propiedad, pero A TRAVÉS DE LA API: así se prueba también la validación y el redondeo
@settings(
    max_examples=40,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(a=fracciones, n=replicas)
def test_api_mas_replicas_nunca_bajan_la_disponibilidad(api, a, n):
    url = "/api/v1/disponibilidad/paralelo"
    con_n = api.post(url, json={"disponibilidad": a, "replicas": n}).json()["disponibilidad_total"]
    con_n_mas_1 = api.post(url, json={"disponibilidad": a, "replicas": n + 1}).json()["disponibilidad_total"]
    assert con_n_mas_1 >= con_n
