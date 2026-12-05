"""Arranque del contenedor (python -m simulador) y trazas distribuidas entre servicios."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import Decision

from pruebas.conftest import Reloj, armar_sistema
from simulador import __main__ as arranque
from simulador.comun import MuestreoPorSegundo, configurar_trazas


def test_cada_servicio_tiene_su_modulo_y_su_puerto_del_contrato() -> None:
    puertos = {servicio: puerto for servicio, (_, puerto) in arranque.SERVICIOS.items()}
    assert puertos == {
        "ms-catalogo": 8001,
        "ms-inventario": 8002,
        "ms-pedidos": 8003,
        "ms-pagos": 8004,
        "bff-web": 8080,
        "keycloak": 8090,
    }


def test_un_servicio_desconocido_no_arranca() -> None:
    with pytest.raises(SystemExit, match="SIM_SERVICIO desconocido"):
        arranque.elegir("ms-inventada")


def test_main_arranca_uvicorn_con_la_fabrica_del_servicio(monkeypatch: pytest.MonkeyPatch) -> None:
    llamadas: list[dict[str, Any]] = []
    monkeypatch.setattr(arranque.uvicorn, "run", lambda app, **kw: llamadas.append({"app": app, **kw}))
    monkeypatch.setenv("SIM_SERVICIO", "ms-pedidos")
    monkeypatch.delenv("SIM_PUERTO", raising=False)
    arranque.main()
    monkeypatch.setenv("SIM_PUERTO", "9003")
    arranque.main()
    assert llamadas[0]["app"] == "simulador.pedidos:crear_app" and llamadas[0]["factory"] is True
    assert [ll["port"] for ll in llamadas] == [8003, 9003]
    assert llamadas[0]["timeout_graceful_shutdown"] == 20


async def test_una_compra_deja_una_sola_traza_con_cinco_servicios() -> None:
    exportador = InMemorySpanExporter()
    sistema = armar_sistema(exportador=exportador)
    async with sistema.cliente("bff-web") as bff:
        r = await bff.post(
            "/bff/v1/compras", json={"sku": "CAF-001", "unidades": 1, "medio_pago": "tarjeta"}, headers=sistema.auth()
        )
    assert r.status_code == 201
    tramos = exportador.get_finished_spans()
    por_traza: dict[int, set[str]] = {}
    for tramo in tramos:
        por_traza.setdefault(tramo.context.trace_id, set()).add(str(tramo.resource.attributes["service.name"]))
    # La traza de la compra (la que empieza en el BFF) cruza todos los servicios del recorrido
    compra = max(por_traza.values(), key=len)
    assert {"bff-web", "ms-pedidos", "ms-catalogo", "ms-inventario", "ms-pagos"} <= compra


# ---------- Muestreo de trazas ----------


def test_el_muestreo_guarda_hasta_n_trazas_por_segundo_y_se_recarga_con_el_tiempo() -> None:
    reloj = Reloj()
    muestreo = MuestreoPorSegundo(2, reloj=reloj)
    decisiones = [muestreo.should_sample(None, 1, "x").decision for _ in range(3)]
    assert decisiones == [Decision.RECORD_AND_SAMPLE, Decision.RECORD_AND_SAMPLE, Decision.DROP]
    reloj.avanzar(0.5)  # medio segundo = una ficha nueva
    assert muestreo.should_sample(None, 1, "x").decision == Decision.RECORD_AND_SAMPLE
    assert muestreo.should_sample(None, 1, "x").decision == Decision.DROP
    reloj.avanzar(60)  # la cubeta no acumula más de un segundo de fichas
    assert [muestreo.should_sample(None, 1, "x").decision.is_sampled() for _ in range(3)] == [True, True, False]
    assert muestreo.get_description() == "MuestreoPorSegundo{2}"


def test_con_limite_una_peticion_que_ya_viene_muestreada_se_traza_igual() -> None:
    proveedor = configurar_trazas(
        FastAPI(), httpx.AsyncClient(), "prueba", "", InMemorySpanExporter(), trazas_por_segundo=0.001
    )
    assert proveedor is not None
    rastreador = proveedor.get_tracer("prueba")
    with rastreador.start_as_current_span("primera") as primera:  # gasta la única ficha
        assert primera.is_recording()
    with rastreador.start_as_current_span("segunda") as segunda:
        assert not segunda.is_recording()  # sin padre y sin fichas: no se guarda
    padre = trace.NonRecordingSpan(
        trace.SpanContext(trace_id=7, span_id=9, is_remote=True, trace_flags=trace.TraceFlags(1))
    )
    with rastreador.start_as_current_span("hija", context=trace.set_span_in_context(padre)) as hija:
        assert hija.is_recording()  # quien llamó ya la muestreó: se respeta
