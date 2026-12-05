"""Pruebas de persistencia (criterio D2): el repositorio SQL cumple el mismo contrato que memoria
y los datos sobreviven a un reinicio (se crea una app nueva sobre el mismo archivo SQLite)."""

import pytest
from fastapi.testclient import TestClient

from app.config import Configuracion
from app.dominio.modelos import Escenario, ServicioEscenario
from app.errores import EscenarioDuplicado, EscenarioNoEncontrado
from app.main import crear_app
from app.repositorios import crear_repositorio
from app.repositorios.memoria import RepositorioMemoria
from app.repositorios.sql import RepositorioSQL, crear_motor
from app.resiliencia import RepositorioConCircuito
from tests.conftest import AMBITOS_TODOS, auth, cuerpo_escenario


def _escenario(nombre: str = "base") -> Escenario:
    return Escenario(nombre=nombre, slo=0.99, servicios=[ServicioEscenario("pagos", 0.999, 2)], creado_por="ana")


# Las mismas pruebas corren contra los DOS repositorios: si pasan en ambos, el Protocol se cumple.
@pytest.fixture(params=["memoria", "sql"])
def repo(request):
    return RepositorioMemoria() if request.param == "memoria" else RepositorioSQL(crear_motor("sqlite://"))


def test_contrato_crear_obtener_listar(repo):
    creado = repo.crear(_escenario("a"))
    repo.crear(_escenario("b"))
    assert creado.id == 1
    assert repo.obtener(1).servicios == [ServicioEscenario("pagos", 0.999, 2)]
    pagina, total = repo.listar(limite=1, desplazamiento=1)
    assert total == 2 and [e.nombre for e in pagina] == ["b"]
    assert repo.contar() == 2


def test_contrato_duplicado_y_no_encontrado(repo):
    repo.crear(_escenario("a"))
    with pytest.raises(EscenarioDuplicado):
        repo.crear(_escenario("a"))
    with pytest.raises(EscenarioNoEncontrado):
        repo.obtener(99)
    with pytest.raises(EscenarioNoEncontrado):
        repo.eliminar(99)
    with pytest.raises(EscenarioNoEncontrado):
        repo.reemplazar(99, _escenario("z"))


def test_contrato_reemplazar_conserva_autoria_y_eliminar_es_fisico(repo):
    repo.crear(_escenario("a"))
    cambiado = repo.reemplazar(
        1, Escenario(nombre="a2", slo=0.9, servicios=[ServicioEscenario("x", 0.9, 1)], creado_por="otro")
    )
    assert cambiado.nombre == "a2" and cambiado.creado_por == "ana"  # el autor original NO cambia
    repo.eliminar(1)
    assert repo.contar() == 0


def test_la_fabrica_elige_el_repositorio_por_configuracion(tmp_path):
    assert isinstance(crear_repositorio(Configuracion(tipo_repositorio="memoria")), RepositorioMemoria)
    sql = crear_repositorio(Configuracion(tipo_repositorio="sql", url_bd=f"sqlite:///{tmp_path}/x.db"))
    # Parcial 3: el repositorio SQL llega envuelto en el circuito (mismo Protocol, una capa más)
    assert isinstance(sql, RepositorioConCircuito)
    assert isinstance(sql._repo, RepositorioSQL)


def test_los_datos_sobreviven_al_reinicio(tmp_path, emisor):
    """Escenario guardado → 'se apaga' el servicio → arranca otro sobre el mismo archivo → sigue ahí."""
    cfg = Configuracion(entorno="test", tipo_repositorio="sql", url_bd=f"sqlite:///{tmp_path}/datos/conf.db")
    cabecera = auth(emisor.token(ambitos=AMBITOS_TODOS, sub="omar"))

    primera = TestClient(crear_app(cfg), headers=cabecera)
    assert primera.post("/api/v1/escenarios", json=cuerpo_escenario()).status_code == 201

    segunda = TestClient(crear_app(cfg), headers=cabecera)  # app NUEVA = proceso reiniciado
    r = segunda.get("/api/v1/escenarios/1")
    assert r.status_code == 200
    assert r.json()["nombre"] == "cadena-compra" and r.json()["creado_por"] == "omar"
    assert segunda.get("/api/v1/escenarios").headers["X-Total-Count"] == "1"
