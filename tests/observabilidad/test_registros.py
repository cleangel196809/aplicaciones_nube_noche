"""Observabilidad bajo prueba (semana 6): los registros traen request_id y trace_id, y no filtran datos prohibidos.

Hay dos partes:
  1. Revisión estática de TODOS los servicios: nada de print() y ninguna línea de log con claves prohibidas.
  2. Prueba dinámica del módulo `app/observabilidad.py` REAL de cada servicio que ya lo tenga
     (se salta mientras un servicio no lo integra).
"""
import importlib.util
import json
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

RAIZ = Path(__file__).resolve().parents[2]
SERVICIOS = sorted(p.name for p in (RAIZ / "servicios").iterdir() if p.is_dir())

# Datos que jamás deben salir en un registro (Ley 1581 de 2012)
PROHIBIDAS = ("password", "contrasena", "token", "authorization", "tarjeta", "cvv", "documento", "correo", "email",
              "telefono", "secret")
# Una llamada de log con una clave prohibida como argumento: log.info("x", password=...)
LOG_CON_PROHIBIDA = re.compile(r"\blog(?:ger)?\.\w+\([^)]*\b(" + "|".join(PROHIBIDAS) + r")\s*=", re.IGNORECASE)


# ---------- 1. Revisión estática ----------


@pytest.mark.parametrize("servicio", SERVICIOS)
def test_ningun_print_ni_log_con_datos_prohibidos(servicio):
    archivos = list((RAIZ / "servicios" / servicio / "app").rglob("*.py"))
    if not archivos:
        pytest.skip(f"{servicio} aún no tiene código")
    for archivo in archivos:
        texto = archivo.read_text(encoding="utf-8")
        assert not re.search(r"^\s*print\(", texto, re.MULTILINE), f"{servicio}/{archivo.name}: usa print()"
        assert not LOG_CON_PROHIBIDA.search(texto), f"{servicio}/{archivo.name}: registra un dato prohibido"


def test_el_detector_de_logs_prohibidos_funciona():
    # Prueba del detector mismo, para que la revisión anterior no pase "por casualidad"
    assert LOG_CON_PROHIBIDA.search('log.info("login", password=clave)')
    assert LOG_CON_PROHIBIDA.search('logger.warning("x", token=t)')
    assert not LOG_CON_PROHIBIDA.search('log.info("peticion", ruta=ruta, estado=200)')


# ---------- 2. Módulo real de cada servicio ----------


def _cargar_observabilidad(servicio: str):
    ruta = RAIZ / "servicios" / servicio / "app" / "observabilidad.py"
    if not ruta.exists():
        pytest.skip(f"{servicio} aún no tiene app/observabilidad.py (semana 6 pendiente en ese servicio)")
    # Se carga por ruta con un nombre propio para no chocar con el paquete `app` de otro servicio
    spec = importlib.util.spec_from_file_location(f"observabilidad_{servicio.replace('-', '_')}", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _lineas_json(salida: str) -> list[dict]:
    return [json.loads(linea) for linea in salida.splitlines() if linea.startswith("{")]


@pytest.mark.parametrize("servicio", SERVICIOS)
def test_los_registros_son_json_con_request_id_y_trace_id(servicio, capsys):
    obs = _cargar_observabilidad(servicio)
    obs.configurar_registros("INFO")
    app = FastAPI()
    obs.instalar_correlacion(app, servicio)

    @app.get("/api/v1/algo")
    def algo():
        return {"ok": True}

    r = TestClient(app).get("/api/v1/algo", headers={"X-Request-Id": "abc123"})
    assert r.headers["X-Request-Id"] == "abc123"  # el recibido se respeta
    registro = [d for d in _lineas_json(capsys.readouterr().out) if d.get("event") == "peticion"][-1]
    assert registro["request_id"] == "abc123" and "trace_id" in registro and registro["servicio"] == servicio


@pytest.mark.parametrize("servicio", SERVICIOS)
def test_los_datos_prohibidos_se_censuran(servicio, capsys):
    import structlog

    obs = _cargar_observabilidad(servicio)
    obs.configurar_registros("INFO")
    structlog.get_logger().info("prueba", password="123", tarjeta="4111", correo="a@b.co", usuario="ana")
    datos = _lineas_json(capsys.readouterr().out)[-1]
    assert datos["password"] == "***" and datos["tarjeta"] == "***" and datos["correo"] == "***"
    assert datos["usuario"] == "ana"  # lo que no es sensible se conserva
