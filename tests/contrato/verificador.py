"""Compara un contrato (contratos.yaml) con el /openapi.json que publica un servicio."""
from pathlib import Path

import yaml

# Ruta del archivo contratos.yaml (en la misma carpeta que este archivo)
ARCHIVO = Path(__file__).with_name("contratos.yaml")


# Lee contratos.yaml y lo devuelve como diccionario de Python
def cargar_contratos() -> dict:
    return yaml.safe_load(ARCHIVO.read_text(encoding="utf-8"))


# Junta las rutas del Parcial 1 y las del Parcial 2 en un solo diccionario {ruta: {verbo: codigo}}
def rutas_completas(contrato: dict) -> dict:
    rutas: dict = {}
    for grupo in ("rutas", "rutas_p2"):
        for ruta, verbos in contrato.get(grupo, {}).items():
            rutas.setdefault(ruta, {}).update(verbos)
    return rutas


# Lista lo que falta (title, version, rutas, verbos y codigos). Lista vacia = cumple el contrato
def incumplimientos(contrato: dict, openapi: dict) -> list[str]:
    faltan = []
    # 1. El openapi debe declarar title y version
    info = openapi.get("info", {})
    if not info.get("title"):
        faltan.append("falta info.title")
    if not info.get("version"):
        faltan.append("falta info.version")
    # 2. Cada ruta acordada debe existir con cada uno de sus verbos y con su codigo de exito
    publicadas = openapi.get("paths", {})
    for ruta, verbos in rutas_completas(contrato).items():
        if ruta not in publicadas:
            faltan.append(f"falta la ruta {ruta}")
            continue
        for verbo, codigo in verbos.items():
            if verbo not in publicadas[ruta]:
                faltan.append(f"falta {verbo.upper()} {ruta}")
            elif str(codigo) not in publicadas[ruta][verbo].get("responses", {}):
                faltan.append(f"falta el codigo {codigo} en {verbo.upper()} {ruta}")
    return faltan
