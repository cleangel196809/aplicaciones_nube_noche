"""Pruebas de observabilidad (criterio D4): registros JSON correlacionados, censura, métricas y trazas."""

import json

import structlog
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.main import VERSION, crear_app
from app.observabilidad import configurar_registros, configurar_trazas
from tests.conftest import AMBITOS_TODOS, auth, cuerpo_escenario


def _lineas_json(salida: str) -> list[dict]:
    """Convierte lo que structlog escribió por stdout en una lista de diccionarios."""
    return [json.loads(linea) for linea in salida.splitlines() if linea.startswith("{")]


def test_registro_json_con_request_id_y_cabecera_de_respuesta(api, capsys):
    r = api.get("/api/v1/escenarios", headers=dict(api.headers) | {"X-Request-Id": "abc123"})
    assert r.headers["X-Request-Id"] == "abc123"  # el recibido se respeta (así se sigue entre servicios)
    registro = [d for d in _lineas_json(capsys.readouterr().out) if d["event"] == "peticion"][-1]
    assert registro["request_id"] == "abc123" and registro["estado"] == 200
    assert registro["servicio"] == "ms-confiabilidad" and "trace_id" in registro and "span_id" in registro


def test_se_genera_un_request_id_si_no_llega(cliente):
    assert len(cliente.get("/health/live").headers["X-Request-Id"]) == 32


def test_la_escritura_deja_el_sub_en_el_registro(api, capsys):
    api.post("/api/v1/escenarios", json=cuerpo_escenario())
    creado = [d for d in _lineas_json(capsys.readouterr().out) if d["event"] == "escenario_creado"][-1]
    assert creado["creado_por"] == "omar.operador"  # el sub del token, no un campo del cuerpo
    assert creado["request_id"]  # y se puede correlacionar con la petición


def test_datos_prohibidos_se_censuran(capsys):
    configurar_registros("INFO")
    structlog.get_logger().info("login", password="123", tarjeta="4111", correo="a@b.co", usuario="ana")
    datos = _lineas_json(capsys.readouterr().out)[-1]
    assert datos["password"] == "***" and datos["tarjeta"] == "***" and datos["correo"] == "***"
    assert datos["usuario"] == "ana"  # lo que no es sensible se conserva


def test_el_token_nunca_aparece_en_los_registros(api, capsys):
    token = api.headers["Authorization"].removeprefix("Bearer ")
    api.post("/api/v1/escenarios", json=cuerpo_escenario())
    api.get("/api/v1/escenarios")
    salida = capsys.readouterr().out
    assert token not in salida and "Bearer" not in salida


def test_metricas_propias_con_nombres_exactos_y_baja_cardinalidad(api):
    api.post("/api/v1/escenarios", json=cuerpo_escenario(nombre="metricas-1"))
    api.get("/api/v1/escenarios/1")
    texto = api.get("/metrics").text
    # Los tres instrumentos del contrato compartido (CONVENCIONES-P2 §6)
    assert "confiabilidad_escenarios_calculados_total" in texto
    assert "confiabilidad_calculo_duracion_segundos" in texto
    assert "confiabilidad_escenarios_guardados" in texto
    # Atributos finitos (operacion): jamás el nombre del escenario ni su id como etiqueta
    assert 'operacion="crear"' in texto
    assert "metricas-1" not in texto and "escenario_id=" not in texto


# ---------- Trazas ----------


def test_tramo_manual_lleva_recurso_y_atributos(emisor, config):
    memoria = InMemorySpanExporter()
    app = crear_app(config, exportador=memoria)
    cliente = TestClient(app, headers=auth(emisor.token(ambitos=AMBITOS_TODOS)))
    assert cliente.post("/api/v1/escenarios", json=cuerpo_escenario()).status_code == 201
    app.state.proveedor_trazas.force_flush()  # el BatchSpanProcessor exporta en lotes: aquí se fuerza el envío
    tramos = {t.name: t for t in memoria.get_finished_spans()}
    assert "confiabilidad.calcular" in tramos  # el tramo manual con nombre de BAJA cardinalidad
    tramo = tramos["confiabilidad.calcular"]
    assert tramo.attributes["confiabilidad.operacion"] == "crear"
    assert tramo.attributes["confiabilidad.servicios"] == 5
    assert tramo.resource.attributes["service.name"] == "ms-confiabilidad"
    assert tramo.resource.attributes["service.version"] == VERSION  # la versión sale de main.py
    assert tramo.resource.attributes["deployment.environment"] == "test"


def test_la_traza_continua_la_del_llamador_y_el_registro_la_comparte(emisor, config, capsys):
    """Propagación entre servicios: el BFF manda `traceparent` y este servicio continúa LA MISMA traza."""
    memoria = InMemorySpanExporter()
    app = crear_app(config, exportador=memoria)
    cliente = TestClient(app, headers=auth(emisor.token(ambitos=AMBITOS_TODOS)))
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    cliente.get("/api/v1/escenarios", headers={"traceparent": f"00-{trace_id}-00f067aa0ba902b7-01"})
    app.state.proveedor_trazas.force_flush()
    tramos = memoria.get_finished_spans()
    assert tramos and all(format(t.context.trace_id, "032x") == trace_id for t in tramos)
    registro = [d for d in _lineas_json(capsys.readouterr().out) if d["event"] == "peticion"][-1]
    assert registro["trace_id"] == trace_id  # el mismo trace_id en el registro y en la traza


def test_configurar_trazas_con_exportador_en_memoria():
    memoria = InMemorySpanExporter()
    proveedor = configurar_trazas("ms-prueba", "2.0.0", "test", "http://x:4317", exportador=memoria)
    with proveedor.get_tracer("t").start_as_current_span("prueba.tramo"):
        pass
    proveedor.force_flush()
    [tramo] = memoria.get_finished_spans()
    assert tramo.name == "prueba.tramo"
    assert tramo.resource.attributes["service.name"] == "ms-prueba"
