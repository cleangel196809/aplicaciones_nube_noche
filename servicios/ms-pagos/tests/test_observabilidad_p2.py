"""D4 · Observabilidad: registros JSON correlacionados y sin datos sensibles,
métricas con nombres exactos y traza completa pagos → catálogo/inventario."""

import json
import re

import httpx
import pytest
from fastapi.testclient import TestClient
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from tests.conftest import dependencias_sanas
from tests.helpers_jwt import Emisor

URL = "/api/v1/autorizaciones"
VALIDA = {"sku": "CAF-001", "unidades": 2, "medio_pago": "tarjeta"}


def lineas_json(salida: str) -> list[dict]:
    return [json.loads(linea) for linea in salida.splitlines() if linea.startswith("{")]


# --- Registros -----------------------------------------------------------------------


def test_registro_json_con_request_id_trace_id_y_duracion(cliente_con, capsys):
    r = cliente_con().post(URL, json=VALIDA, headers={"X-Request-Id": "abc123"})
    assert r.headers["X-Request-Id"] == "abc123"  # el recibido se respeta
    [linea] = [d for d in lineas_json(capsys.readouterr().out) if d.get("event") == "peticion"]
    assert linea["request_id"] == "abc123"
    assert linea["servicio"] == "ms-pagos"
    assert linea["estado"] == 201
    assert re.fullmatch(r"[0-9a-f]{32}", linea["trace_id"]) and set(linea["trace_id"]) != {"0"}
    assert "duracion_ms" in linea


def test_se_genera_request_id_si_no_llega(cliente_con):
    assert re.fullmatch(r"[0-9a-f]{32}", cliente_con().get("/health").headers["X-Request-Id"])


def test_datos_prohibidos_se_censuran(capsys):
    import structlog

    from app.observabilidad import configurar_registros

    configurar_registros("INFO")
    structlog.get_logger().info(
        "prueba", tarjeta="4111111111111111", cvv="123", token="eyJ...", medio_pago="tarjeta"
    )
    [datos] = [d for d in lineas_json(capsys.readouterr().out) if d.get("event") == "prueba"]
    assert datos["tarjeta"] == datos["cvv"] == datos["token"] == "***"
    assert datos["medio_pago"] == "tarjeta"  # el medio de pago no es un dato sensible


def test_el_token_del_usuario_nunca_sale_en_los_registros(cliente_con, monkeypatch, capsys):
    e = Emisor()
    monkeypatch.setenv("PAGOS_SEGURIDAD_ACTIVA", "true")
    monkeypatch.setattr("app.seguridad._jwks", lambda: e.jwks)
    token = e.token(ambitos="pagos:autorizar")
    r = cliente_con().post(URL, json=VALIDA, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 201
    salida = capsys.readouterr().out
    assert token not in salida
    assert token.split(".")[1] not in salida  # ni siquiera un fragmento


# --- Métricas -------------------------------------------------------------------------


def valor(texto: str, metrica: str, resultado: str | None = None) -> float:
    filtro = f'resultado="{resultado}"' if resultado else ""
    for linea in texto.splitlines():
        if linea.startswith(metrica + "{") and filtro in linea:
            return float(linea.rsplit(" ", 1)[1])
    return 0.0


def test_metricas_con_nombres_exactos_y_resultado(cliente_con):
    c = cliente_con()
    antes = c.get("/metrics").text
    c.post(URL, json=VALIDA)  # autorizada
    c.post(URL, json={**VALIDA, "unidades": 30})  # 1.155.000 > máximo → rechazada
    c.post(URL, json={**VALIDA, "sku": "QUE-001", "unidades": 21})  # sin_stock
    r = c.get("/metrics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    t = r.text

    for resultado in ("autorizada", "rechazada", "sin_stock"):
        aumento = valor(t, "pagos_autorizaciones_total", resultado) - valor(
            antes, "pagos_autorizaciones_total", resultado
        )
        assert aumento == 1, resultado
    assert "pagos_autorizacion_duracion_segundos_bucket{" in t
    assert 'le="0.3"' in t  # frontera del SLO de latencia
    assert valor(t, "pagos_autorizaciones_en_curso") == 0  # todas terminaron


def test_metricas_sin_atributos_de_alta_cardinalidad(cliente_con):
    c = cliente_con()
    c.post(URL, json=VALIDA)
    texto = c.get("/metrics").text
    lineas = [x for x in texto.splitlines() if x.startswith("pagos_")]
    assert lineas
    for linea in lineas:
        assert not re.search(r"sku=|autorizacion_id=|usuario=|trace_id=|sub=", linea), linea


# --- Trazas ---------------------------------------------------------------------------


@pytest.fixture
def tramos():
    """Captura en memoria los tramos que produce la aplicación."""
    from app.observabilidad import configurar_trazas

    memoria = InMemorySpanExporter()
    configurar_trazas("test", None, procesador=SimpleSpanProcessor(memoria))
    yield memoria
    memoria.clear()


def test_traza_completa_pagos_catalogo_inventario(monkeypatch, tramos):
    from app.config import get_configuracion
    from app.dependencias import obtener_http
    from app.main import crear_app

    get_configuracion.cache_clear()
    app = crear_app()
    http = httpx.AsyncClient(transport=httpx.MockTransport(dependencias_sanas))
    HTTPXClientInstrumentor.instrument_client(http)  # igual que el cliente real del lifespan
    app.dependency_overrides[obtener_http] = lambda: http

    with TestClient(app) as c:
        assert c.post(URL, json=VALIDA, headers={"Idempotency-Key": "k-traza"}).status_code == 201

    spans = tramos.get_finished_spans()
    [manual] = [s for s in spans if s.name == "pagos.autorizar"]
    hijos = [s for s in spans if s.parent and s.parent.span_id == manual.context.span_id]

    # El tramo manual: nombre fijo y valores concretos como atributos.
    assert manual.attributes["pago.resultado"] == "autorizada"
    assert manual.attributes["pago.medio_pago"] == "tarjeta"
    assert manual.attributes["pago.idempotente"] is True
    assert manual.resource.attributes["service.name"] == "ms-pagos"
    assert manual.resource.attributes["service.version"] == "2.0.0"

    # Sus hijos son las dos llamadas a catálogo e inventario, en la misma traza.
    urls = sorted(str(s.attributes.get("url.full") or s.attributes.get("http.url")) for s in hijos)
    assert any(":8001/api/v1/productos/CAF-001" in u for u in urls)
    assert any(":8002/api/v1/existencias/CAF-001" in u for u in urls)
    assert {s.context.trace_id for s in hijos} == {manual.context.trace_id}

    # Y el tramo manual cuelga del tramo del servidor (POST /api/v1/autorizaciones).
    [servidor] = [s for s in spans if s.context.span_id == manual.parent.span_id]
    assert "POST" in servidor.name


def test_metricas_http_usan_la_plantilla_de_la_ruta(cliente_con):
    """Cardinalidad baja también en las métricas HTTP: una serie por ruta, no por id."""
    c = cliente_con()
    id_ = c.post(URL, json=VALIDA).json()["autorizacion_id"]
    c.get(f"{URL}/{id_}")
    texto = c.get("/metrics").text
    assert 'http_route="/api/v1/autorizaciones/{autorizacion_id}"' in texto
    assert id_ not in texto
