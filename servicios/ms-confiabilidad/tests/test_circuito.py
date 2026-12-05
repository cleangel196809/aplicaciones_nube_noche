"""Circuito hacia la base (Parcial 3, F5 "prueba del circuito" y comprobación 11 del clúster).

Se usa un reloj falso: así se prueba "pasaron 10 segundos" sin dormir de verdad, y la prueba
tarda milisegundos y da siempre el mismo resultado.
"""

import time

import pytest
from fastapi.testclient import TestClient

from app.errores import BaseNoDisponible, EscenarioNoEncontrado
from app.main import crear_app
from app.repositorios.memoria import RepositorioMemoria
from app.repositorios.sql import RepositorioSQL, crear_motor
from app.resiliencia import ABIERTO, CERRADO, MEDIO_ABIERTO, Circuito, CircuitoAbierto, RepositorioConCircuito
from tests.conftest import AMBITOS_TODOS, auth


class Reloj:
    """Reloj que solo avanza cuando la prueba lo dice."""

    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora

    def avanzar(self, segundos: float) -> None:
        self.ahora += segundos


class BaseCaida:
    """Repositorio que imita PostgreSQL apagado: cada llamada falla como lo traduce RepositorioSQL."""

    def __init__(self) -> None:
        self.llamadas = 0
        self.caida = True
        self._sano = RepositorioMemoria()

    def _tocar(self) -> None:
        self.llamadas += 1
        if self.caida:
            raise BaseNoDisponible("OperationalError")

    def listar(self, limite, desplazamiento):
        self._tocar()
        return self._sano.listar(limite, desplazamiento)

    def obtener(self, escenario_id):
        self._tocar()
        return self._sano.obtener(escenario_id)

    def crear(self, escenario):
        self._tocar()
        return self._sano.crear(escenario)

    def reemplazar(self, escenario_id, escenario):
        self._tocar()
        return self._sano.reemplazar(escenario_id, escenario)

    def eliminar(self, escenario_id):
        self._tocar()
        self._sano.eliminar(escenario_id)

    def contar(self):
        self._tocar()
        return self._sano.contar()


def falla():
    raise RuntimeError("base caída")


# ---------- El circuito solo ----------


def test_se_abre_tras_n_fallos_seguidos_y_ya_no_intenta():
    circuito = Circuito(3, 10, reloj=Reloj())
    for _ in range(3):
        with pytest.raises(RuntimeError):
            circuito.llamar(falla)
    assert circuito.estado == ABIERTO
    intentos = []
    with pytest.raises(CircuitoAbierto) as info:
        circuito.llamar(lambda: intentos.append(1))
    assert intentos == []  # abierto: ni siquiera se llama a la base
    assert info.value.reintentar_en == 10


def test_un_exito_reinicia_la_cuenta_de_fallos():
    circuito = Circuito(3, 10, reloj=Reloj())
    for _ in range(2):
        with pytest.raises(RuntimeError):
            circuito.llamar(falla)
    assert circuito.llamar(lambda: "ok") == "ok"
    for _ in range(2):
        with pytest.raises(RuntimeError):
            circuito.llamar(falla)
    assert circuito.estado == CERRADO  # 2 + 2 fallos no son 3 SEGUIDOS


def test_medio_abierto_deja_pasar_una_prueba_y_si_sale_bien_se_cierra():
    reloj = Reloj()
    circuito = Circuito(1, 10, reloj=reloj)
    with pytest.raises(RuntimeError):
        circuito.llamar(falla)
    reloj.avanzar(4)
    with pytest.raises(CircuitoAbierto) as info:
        circuito.llamar(lambda: None)
    assert info.value.reintentar_en == 6  # Retry-After honesto: faltan 6 s, no 10
    reloj.avanzar(6)
    assert circuito.estado == MEDIO_ABIERTO
    assert circuito.llamar(lambda: 42) == 42
    assert circuito.estado == CERRADO


def test_si_la_prueba_falla_vuelve_a_abrirse_otro_periodo_completo():
    reloj = Reloj()
    circuito = Circuito(1, 10, reloj=reloj)
    with pytest.raises(RuntimeError):
        circuito.llamar(falla)
    reloj.avanzar(10)
    with pytest.raises(RuntimeError):
        circuito.llamar(falla)
    reloj.avanzar(9)
    assert circuito.estado == ABIERTO


def test_en_medio_abierto_solo_pasa_una_llamada_a_la_vez():
    reloj = Reloj()
    circuito = Circuito(1, 10, reloj=reloj)
    with pytest.raises(RuntimeError):
        circuito.llamar(falla)
    reloj.avanzar(10)

    def prueba_lenta():
        # Mientras la prueba está en curso, otra llamada se rechaza al instante
        with pytest.raises(CircuitoAbierto):
            circuito.llamar(lambda: None)
        return "ok"

    assert circuito.llamar(prueba_lenta) == "ok"
    assert circuito.estado == CERRADO


def test_los_errores_de_negocio_no_abren_el_circuito():
    circuito = Circuito(1, 10, ignorar=(EscenarioNoEncontrado,), reloj=Reloj())

    def no_existe():
        raise EscenarioNoEncontrado(7)

    for _ in range(5):
        with pytest.raises(EscenarioNoEncontrado):
            circuito.llamar(no_existe)
    assert circuito.estado == CERRADO  # un 404 significa que la base SÍ respondió


def test_repositorio_con_circuito_traduce_a_base_no_disponible():
    reloj = Reloj()
    base = BaseCaida()
    repo = RepositorioConCircuito(base, fallos=2, reset_segundos=5, reloj=reloj)
    for _ in range(2):
        with pytest.raises(BaseNoDisponible):
            repo.contar()
    with pytest.raises(BaseNoDisponible) as info:
        repo.listar(10, 0)
    assert info.value.motivo == "circuito abierto"
    assert info.value.reintentar_en == 5
    assert base.llamadas == 2  # la tercera llamada ni llegó a la base
    base.caida = False
    reloj.avanzar(5)
    assert repo.contar() == 0
    assert repo.estado == CERRADO


def test_postgres_inalcanzable_es_base_no_disponible_y_no_un_500():
    # Puerto 1 de localhost: nadie escucha, el driver falla al conectar (como con el Pod de la base caído)
    repo = RepositorioSQL(crear_motor("postgresql+psycopg://andino@127.0.0.1:1/confiabilidad", 1))
    with pytest.raises(BaseNoDisponible):
        repo.contar()


# ---------- La API completa con la base caída ----------


@pytest.fixture
def base_caida(config, emisor):
    reloj = Reloj()
    base = BaseCaida()
    repo = RepositorioConCircuito(base, fallos=3, reset_segundos=10, reloj=reloj)
    api = TestClient(crear_app(config, repositorio=repo), headers=auth(emisor.token(ambitos=AMBITOS_TODOS)))
    return api, base, reloj


def test_con_la_base_caida_responde_503_rapido_y_nunca_500(base_caida):
    api, base, _ = base_caida
    for _ in range(3):
        r = api.get("/api/v1/escenarios")
        assert r.status_code == 503
        assert "Retry-After" in r.headers
    inicio = time.perf_counter()
    r = api.get("/api/v1/escenarios")
    duracion = time.perf_counter() - inicio
    assert r.status_code == 503
    assert r.headers["Retry-After"] == "10"
    assert "circuito abierto" in r.json()["detail"]
    assert duracion < 0.5  # sin esperar ningún timeout de conexión
    assert base.llamadas == 3
    assert api.get("/diagnostico").json()["estado_circuito_base"] == "open"


def test_base_caida_saca_al_pod_del_servicio_pero_no_lo_reinicia(base_caida):
    api, _, _ = base_caida
    assert api.get("/health/ready").status_code == 503  # readiness falla: Kubernetes deja de mandarle tráfico
    assert api.get("/health/live").status_code == 200  # liveness sigue bien: RESTARTS no sube


def test_cuando_la_base_vuelve_el_circuito_se_cierra_solo(base_caida):
    api, base, reloj = base_caida
    for _ in range(3):
        api.get("/api/v1/escenarios")
    base.caida = False
    assert api.get("/health/ready").status_code == 503  # todavía abierto: ni se intenta
    reloj.avanzar(10)
    assert api.get("/health/ready").status_code == 200  # medio abierto, la prueba sale bien
    assert api.get("/diagnostico").json()["estado_circuito_base"] == "closed"


def test_el_pod_arranca_aunque_la_base_todavia_no_exista(config):
    # Antes el arranque contaba los escenarios y, sin base, el proceso moría (CrashLoopBackOff)
    app = crear_app(config, repositorio=RepositorioConCircuito(BaseCaida(), 3, 10))
    with TestClient(app) as cliente:  # el "with" ejecuta el ciclo de vida completo
        assert cliente.get("/health/live").status_code == 200
        assert cliente.get("/health/ready").status_code == 503
