"""Repositorio SQL: los datos y las claves de idempotencia sobreviven al reinicio."""

from decimal import Decimal

import httpx
from fastapi.testclient import TestClient

from app.dependencias import obtener_http
from app.dominio import Autorizacion, EstadoAutorizacion, Evento
from app.repositorios.sql import AlmacenIdempotenciaSQL, RepositorioAutorizacionesSQL, crear_motor
from tests.conftest import dependencias_sanas

URL = "/api/v1/autorizaciones"
VALIDA = {"sku": "CAF-001", "unidades": 2, "medio_pago": "tarjeta"}


def app_con_bd(monkeypatch, url_bd: str, llamadas: list[str]) -> TestClient:
    """Levanta ms-pagos real con repositorio SQL y dependencias simuladas."""
    from app.config import get_configuracion
    from app.main import crear_app

    monkeypatch.setenv("PAGOS_TIPO_REPOSITORIO", "sql")
    monkeypatch.setenv("PAGOS_URL_BD", url_bd)
    get_configuracion.cache_clear()

    def manejador(request: httpx.Request) -> httpx.Response:
        llamadas.append(str(request.url))
        return dependencias_sanas(request)

    app = crear_app()
    http = httpx.AsyncClient(transport=httpx.MockTransport(manejador))
    app.dependency_overrides[obtener_http] = lambda: http
    return TestClient(app)


def test_idempotencia_sobrevive_al_reinicio(monkeypatch, tmp_path):
    """Criterio D2: autorizar, reiniciar, repetir la clave → mismo autorizacion_id."""
    url_bd = f"sqlite:///{tmp_path / 'pagos.db'}"
    cabecera = {"Idempotency-Key": "pedido-777"}
    llamadas: list[str] = []

    with app_con_bd(monkeypatch, url_bd, llamadas) as c1:
        primera = c1.post(URL, json=VALIDA, headers=cabecera).json()
        c1.put(f"{URL}/{primera['autorizacion_id']}/anulacion")
    llamadas_antes = len(llamadas)

    # «Reinicio»: un proceso nuevo, con memoria vacía, sobre la misma base.
    with app_con_bd(monkeypatch, url_bd, llamadas) as c2:
        r = c2.post(URL, json=VALIDA, headers=cabecera)
        assert r.status_code == 201
        assert r.json()["autorizacion_id"] == primera["autorizacion_id"]
        assert r.headers["Idempotent-Replayed"] == "true"
        assert len(llamadas) == llamadas_antes  # no volvió a consultar ni a cobrar

        # El estado y la auditoría también sobrevivieron.
        assert c2.get(f"{URL}/{primera['autorizacion_id']}").json()["estado"] == "ANULADA"
        eventos = c2.get(f"{URL}/{primera['autorizacion_id']}/eventos").json()
        assert [e["estado"] for e in eventos] == ["AUTORIZADA", "ANULADA"]
        assert c2.get(URL).headers["X-Total-Count"] == "1"


def test_ready_con_base_sql(monkeypatch, tmp_path):
    with app_con_bd(monkeypatch, f"sqlite:///{tmp_path / 'r.db'}", []) as c:
        assert c.get("/health/ready").json()["estado"] == "lista"


async def test_repositorio_sql_conserva_decimal_exacto_y_filtra():
    motor = crear_motor("sqlite://")
    repo = RepositorioAutorizacionesSQL(motor)
    a = Autorizacion(sku="CHO-001", unidades=3, total=Decimal("44700.10"), medio_pago="pse")
    b = Autorizacion(sku="PAN-001", unidades=1, total=Decimal("6200.00"), medio_pago="efectivo")
    await repo.guardar(a)
    await repo.guardar(b)

    leida = await repo.obtener(a.autorizacion_id)
    assert leida.total == Decimal("44700.10")  # sin errores de redondeo
    assert leida.creada_en.tzinfo is not None

    filas, total = await repo.listar(None, "CHO-001", 10, 0)
    assert total == 1 and filas[0].autorizacion_id == a.autorizacion_id

    a.anular()
    await repo.guardar(a)
    filas, total = await repo.listar(EstadoAutorizacion.ANULADA, None, 10, 0)
    assert total == 1


async def test_eventos_y_claves_en_sql():
    motor = crear_motor("sqlite://")
    repo = RepositorioAutorizacionesSQL(motor)
    idem = AlmacenIdempotenciaSQL(motor)
    a = Autorizacion(sku="CAF-001", unidades=1, total=Decimal("38500.00"), medio_pago="pse")
    await repo.guardar(a)
    await repo.agregar_evento(Evento(a.autorizacion_id, EstadoAutorizacion.AUTORIZADA, "ana"))
    await repo.agregar_evento(Evento(a.autorizacion_id, EstadoAutorizacion.ANULADA, "omar"))
    assert [(e.estado, e.sub) for e in await repo.eventos(a.autorizacion_id)] == [
        (EstadoAutorizacion.AUTORIZADA, "ana"),
        (EstadoAutorizacion.ANULADA, "omar"),
    ]

    duenio, _ = await idem.reservar("k1", a.autorizacion_id)
    assert duenio == a.autorizacion_id
    duenio, _ = await idem.reservar("k1", "otro-id")  # la primera gana (clave primaria)
    assert duenio == a.autorizacion_id
    assert await idem.buscar("k1") == a.autorizacion_id
    assert await idem.buscar("k2") is None
    await idem.liberar("k1")
    assert await idem.buscar("k1") is None
