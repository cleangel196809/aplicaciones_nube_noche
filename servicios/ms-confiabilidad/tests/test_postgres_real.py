"""Bonificación: PostgreSQL REAL en un contenedor desechable (Testcontainers).

SQLite no sirve para probar lo que pasa en Kubernetes: ahí hay 3 réplicas (3 procesos, cada
uno con su motor y su pool de conexiones) escribiendo en la MISMA base. Aquí se arma eso de
verdad con postgres:17-alpine. Si no hay Docker, estas pruebas se saltan (no fallan).
"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from app.config import Configuracion
from app.dominio.modelos import Escenario, ServicioEscenario
from app.errores import EscenarioDuplicado
from app.main import crear_app
from app.repositorios import crear_repositorio
from app.repositorios.sql import RepositorioSQL, crear_motor
from tests.conftest import AMBITOS_TODOS, auth, cuerpo_escenario

pytestmark = pytest.mark.postgres_real


@pytest.fixture(scope="module")
def url_postgres():
    postgres = pytest.importorskip("testcontainers.postgres")
    contenedor = postgres.PostgresContainer("postgres:17-alpine", driver="psycopg")
    try:
        contenedor.start()
    except Exception as exc:  # sin Docker (o sin permisos) la prueba se salta con el motivo
        pytest.skip(f"PostgreSQL real no disponible: {type(exc).__name__}")
    yield contenedor.get_connection_url()
    contenedor.stop()


@pytest.fixture
def replicas(url_postgres):
    """Tres 'réplicas' del servicio: tres motores independientes contra la misma base vacía."""
    motores = [crear_motor(url_postgres, timeout_conexion=5) for _ in range(3)]
    SQLModel.metadata.drop_all(motores[0])  # cada prueba arranca con la base vacía
    yield [RepositorioSQL(m) for m in motores]
    for motor in motores:
        motor.dispose()


def _escenario(nombre: str) -> Escenario:
    return Escenario(nombre=nombre, slo=0.995, servicios=[ServicioEscenario("ms-pagos", 0.999, 2)], creado_por="ana")


def test_las_tres_replicas_crean_la_tabla_a_la_vez_sin_chocar(replicas):
    # Arrancan juntas: el candado de PostgreSQL ordena quién crea la tabla
    with ThreadPoolExecutor(max_workers=3) as hilos:
        conteos = list(hilos.map(lambda repo: repo.contar(), replicas))
    assert conteos == [0, 0, 0]


def test_lo_que_guarda_una_replica_lo_ven_las_otras(replicas):
    a, b, c = replicas
    creado = a.crear(_escenario("visto-por-todas"))
    assert b.obtener(creado.id).nombre == "visto-por-todas"
    assert c.contar() == 1


def test_cincuenta_creaciones_simultaneas_con_el_mismo_nombre_solo_una_gana(replicas):
    # 50 peticiones repartidas entre las 3 réplicas, todas con el mismo nombre y al mismo tiempo
    def intentar(i: int) -> str:
        try:
            replicas[i % 3].crear(_escenario("carrera"))
            return "creado"
        except EscenarioDuplicado:
            return "duplicado"

    with ThreadPoolExecutor(max_workers=50) as hilos:
        resultados = list(hilos.map(intentar, range(50)))
    assert resultados.count("creado") == 1
    assert resultados.count("duplicado") == 49
    assert replicas[0].contar() == 1


def test_la_api_sobre_postgres_sobrevive_al_cambio_de_pod(url_postgres, emisor):
    # Pod 1 guarda un escenario; "muere"; el pod 2 (otro proceso, otro motor) lo sigue viendo
    config = Configuracion(entorno="test", tipo_repositorio="sql", url_bd=url_postgres, seguridad_activa=True)
    SQLModel.metadata.drop_all(crear_motor(url_postgres))
    token = auth(emisor.token(ambitos=AMBITOS_TODOS))
    pod1 = TestClient(crear_app(config, repositorio=crear_repositorio(config)), headers=token)
    assert pod1.post("/api/v1/escenarios", json=cuerpo_escenario()).status_code == 201
    pod2 = TestClient(crear_app(config, repositorio=crear_repositorio(config)), headers=token)
    r = pod2.get("/api/v1/escenarios")
    assert r.status_code == 200
    assert r.headers["X-Total-Count"] == "1"
    assert pod2.post("/api/v1/escenarios", json=cuerpo_escenario()).status_code == 409
