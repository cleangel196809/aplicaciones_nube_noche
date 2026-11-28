"""Revisión estática de la seguridad de los servicios REALES del repo (semana 7).

Se salta un servicio mientras no tenga `app/seguridad.py` (su dueño aún no lo integra) y
se activa solo cuando llega. Complementa a la matriz de test_matriz.py: aquí se lee el código real.
"""
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
SERVICIOS = sorted(p.name for p in (RAIZ / "servicios").iterdir() if p.is_dir())


def _app(servicio: str) -> Path:
    carpeta = RAIZ / "servicios" / servicio / "app"
    if not (carpeta / "seguridad.py").exists():
        pytest.skip(f"{servicio} aún no tiene app/seguridad.py (semana 7 pendiente en ese servicio)")
    return carpeta


@pytest.mark.parametrize("servicio", SERVICIOS)
def test_el_token_se_valida_con_rs256_audiencia_y_emisor(servicio):
    codigo = (_app(servicio) / "seguridad.py").read_text(encoding="utf-8")
    assert 'algorithms=["RS256"]' in codigo, "el algoritmo debe estar fijado, no tomarse del token"
    assert "audience=" in codigo and "issuer=" in codigo
    assert '"exp"' in codigo, "debe exigir la expiración"


@pytest.mark.parametrize("servicio", SERVICIOS)
def test_no_hay_atajos_prohibidos(servicio):
    for archivo in _app(servicio).rglob("*.py"):
        texto = archivo.read_text(encoding="utf-8")
        assert not re.search(r"verify_signature[\"']?\s*[:=]\s*False", texto), f"{archivo.name}: verify_signature=False"
        assert "X-Usuario" not in texto, f"{archivo.name}: confía en una cabecera X-Usuario"


@pytest.mark.parametrize("servicio", SERVICIOS)
def test_el_servicio_prueba_401_403_y_los_ataques_de_token(servicio):
    _app(servicio)
    carpeta = RAIZ / "servicios" / servicio / "tests"
    pruebas = "".join(p.read_text(encoding="utf-8") for p in carpeta.glob("test_*.py"))
    for esperado in ("401", "403", "HS256", "none"):
        assert esperado in pruebas, f"las pruebas de {servicio} no cubren {esperado}"


def test_no_hay_secretos_versionados():
    # Rúbrica: credenciales versionadas anulan el criterio de seguridad
    for archivo in (RAIZ / "servicios").rglob("*.py"):
        if ".venv" in archivo.parts:
            continue
        texto = archivo.read_text(encoding="utf-8", errors="ignore")
        assert not re.search(r"client_secret\s*[:=]\s*[\"'][A-Za-z0-9]{8,}", texto), f"secreto en {archivo}"
    versionados = [p for p in (RAIZ / "servicios").rglob(".env") if ".venv" not in p.parts]
    assert not versionados, "hay un .env dentro de servicios/ (debe quedar fuera de git)"
