import asyncio
from threading import Event

import pytest
from httpx import ASGITransport, AsyncClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import ValidationError

from app.config import ConfiguracionCatalogo
from app.errores import (
    FiltroInvalido,
    ProductoDuplicado,
    ProductoNoEncontrado,
    ProductoYaActivo,
)
from app.esquemas import ProductoCrear, ProductoReemplazar
from app.main import crear_app
from app.observabilidad import _censurar, configurar_trazas
from app.repositorios.sql import RepositorioCatalogoMemoria, crear_repositorio
from app.servicios.catalogo import ServicioCatalogo

URL = "/api/v1/productos"
PRODUCTO = {"sku": "TE-001", "nombre": "Té negro", "precio": 1200, "categoria": "te"}


@pytest.mark.parametrize(
    "ajustes",
    [{"nivel_log": "INEXISTENTE"}, {"entorno": "prod", "seguridad_activa": False}],
)
def test_falla_temprano_con_configuracion_invalida(ajustes):
    with pytest.raises(ValidationError):
        ConfiguracionCatalogo(**ajustes)


def test_repositorio_sqlite_conserva_datos_y_controla_ausentes(tmp_path):
    cfg = ConfiguracionCatalogo(
        url_bd=f"sqlite:///{(tmp_path / 'store/catalogo.db').as_posix()}"
    )
    primero = crear_repositorio(cfg)
    primero.crear(PRODUCTO)
    segundo = crear_repositorio(cfg)
    assert segundo.contar_activos() == 2
    assert segundo.obtener("TE-001").precio == 1200
    for operacion, args in (
        (segundo.desactivar, ("ZZZ",)),
        (segundo.restaurar, ("ZZZ",)),
        (segundo.actualizar, ("ZZZ", {"precio": 1500})),
    ):
        with pytest.raises(ProductoNoEncontrado):
            operacion(*args)


def test_repositorio_de_memoria_sin_semilla():
    repo = crear_repositorio(
        ConfiguracionCatalogo(tipo_repositorio="memoria"), sembrar=False
    )
    assert repo.contar_activos() == 0
    repo.crear(PRODUCTO)
    assert repo.actualizar("TE-001", {"precio": 1600}).precio == 1600
    with pytest.raises(ProductoDuplicado):
        repo.crear(PRODUCTO)
    with pytest.raises(ProductoYaActivo):
        repo.restaurar("TE-001")
    with pytest.raises(ProductoNoEncontrado):
        repo.restaurar("ZZZ")


@pytest.mark.asyncio
async def test_traza_http_correlacionada_y_log_censurado(monkeypatch, servicio):
    exportador = InMemorySpanExporter()
    cfg = ConfiguracionCatalogo(entorno="dev", otlp_endpoint="")
    proveedor = configurar_trazas(cfg.servicio, "3.0.0", cfg.entorno, "", exportador)
    monkeypatch.setattr("app.main.get_configuracion", lambda: cfg)
    monkeypatch.setattr("app.main.configurar_trazas", lambda *_: proveedor)
    try:
        async with AsyncClient(
            transport=ASGITransport(app=crear_app(servicio)), base_url="http://test"
        ) as http:
            respuesta = await http.get(URL)
        proveedor.force_flush()
        trazas = exportador.get_finished_spans()
        assert respuesta.status_code == 200
        assert any(
            format(traza.context.trace_id, "032x") == respuesta.headers["X-Trace-Id"]
            for traza in trazas
        )
        assert _censurar(None, "info", {"token": "privado", "sku": "TE-001"}) == {
            "token": "***",
            "sku": "TE-001",
        }
    finally:
        proveedor.shutdown()


@pytest.fixture
def servicio():
    return ServicioCatalogo(RepositorioCatalogoMemoria(), maximo=20)


def test_servicio_con_repositorio_fake(servicio):
    servicio.crear(ProductoCrear(**PRODUCTO))
    filas, total = servicio.listar("te", "TÉ", 1000, 1500, False, 10, 0)
    assert total == 1 and filas[0].sku == "TE-001"
    servicio.reemplazar(
        "TE-001", ProductoReemplazar(nombre="Té blanco", categoria="te", precio=1300)
    )
    assert servicio.obtener("TE-001").precio == 1300
    servicio.eliminar("TE-001")
    with pytest.raises(ProductoNoEncontrado):
        servicio.obtener("TE-001")
    assert servicio.listar(None, None, None, None, True, 20, 0)[1] == 2
    assert servicio.restaurar("TE-001").activo is True
    with pytest.raises(FiltroInvalido, match="maximo"):
        servicio.listar(None, None, None, None, False, 21, 0)


@pytest.mark.asyncio
async def test_asgi_contrato_conflicto_y_validacion(request, emisor):
    token = emisor.token(ambitos="catalogo:escribir")
    headers = {"Authorization": f"Bearer {token}"}
    async with AsyncClient(
        transport=ASGITransport(app=request.getfixturevalue("cliente").app),
        base_url="http://test",
    ) as cliente:
        primera = await cliente.post(URL, json=PRODUCTO, headers=headers)
        repetida = await cliente.post(URL, json=PRODUCTO, headers=headers)
        assert primera.status_code == 201
        assert repetida.status_code == 409 and "TE-001" in repetida.json()["detail"]
        for cambios in ({}, {"precio": None}):
            respuesta = await cliente.patch(
                f"{URL}/TE-001", json=cambios, headers=headers
            )
            assert respuesta.status_code == 422
        assert (await cliente.get(f"{URL}/TE-001")).json()["precio"] == 1200


@pytest.mark.asyncio
async def test_mamparo_devuelve_503_mientras_escritura_sigue_activa(
    monkeypatch, servicio
):
    cfg = ConfiguracionCatalogo(
        entorno="test", seguridad_activa=False, mamparo_max_concurrentes=1
    )
    monkeypatch.setattr("app.main.get_configuracion", lambda: cfg)
    monkeypatch.setattr("app.dependencias.get_configuracion", lambda: cfg)
    entro = Event()
    termino = Event()
    crear = servicio.crear

    def escritura_bloqueada(datos):
        entro.set()
        if not termino.wait(5):
            raise TimeoutError("La escritura de prueba no se liberó")
        return crear(datos)

    monkeypatch.setattr(servicio, "crear", escritura_bloqueada)
    app = crear_app(servicio)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as cliente:
        primera = asyncio.create_task(cliente.post(URL, json=PRODUCTO))
        try:
            assert await asyncio.to_thread(entro.wait, 3)
            segunda = await cliente.post(URL, json={**PRODUCTO, "sku": "TE-002"})
            assert segunda.status_code == 503
            assert segunda.headers["Retry-After"] == "1"
            assert (await cliente.get("/health/live")).status_code == 200
        finally:
            termino.set()
            respuesta = await primera
        assert respuesta.status_code == 201


@pytest.mark.asyncio
async def test_readiness_depende_de_bd_y_liveness_no(monkeypatch, servicio):
    cfg = ConfiguracionCatalogo(entorno="test", replica="catalogo-prueba")
    monkeypatch.setattr("app.main.get_configuracion", lambda: cfg)

    def sin_acceso():
        raise OSError("base no disponible")

    monkeypatch.setattr(servicio, "ping", sin_acceso)
    app = crear_app(servicio)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as cliente:
        viva = await cliente.get("/health/live", headers={"X-Request-Id": "p3-prueba"})
        lista = await cliente.get("/health/ready")
        assert viva.status_code == 200
        assert viva.headers["X-Request-Id"] == "p3-prueba"
        assert viva.headers["X-Replica"] == "catalogo-prueba"
        assert lista.status_code == 503 and "Base de datos" in lista.json()["detail"]
