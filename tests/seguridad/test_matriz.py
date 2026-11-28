"""Matriz de seguridad 401 / 403 / 2xx de los seis servicios (semana 7), con tokens de helpers_jwt.

Se genera desde `ambitos` de contratos.yaml: si alguien cambia un ámbito en el contrato, la matriz
cambia sola. Los servicios reales repiten estos casos en sus propias pruebas (ver tests/README.md).
"""
import pytest
from fastapi.testclient import TestClient

from contrato.verificador import cargar_contratos, rutas_completas
from helpers_jwt import Emisor
from simuladores.seguro import crear_app_segura

CONTRATOS = cargar_contratos()

# Los ámbitos del contrato compartido (docs/CONVENCIONES-P2.md §1)
AMBITOS_VALIDOS = {
    "catalogo:escribir", "catalogo:eliminar",
    "inventario:leer", "inventario:reservar", "inventario:ajustar",
    "pagos:autorizar", "pagos:leer", "pagos:anular",
    "pedidos:crear", "pedidos:leer", "pedidos:cancelar",
    "confiabilidad:leer", "confiabilidad:escribir",
}
# El prefijo del ámbito que le corresponde a cada servicio
PREFIJOS = {"ms-catalogo": "catalogo", "ms-inventario": "inventario", "ms-pagos": "pagos",
            "ms-pedidos": "pedidos", "bff-web": "pedidos", "ms-confiabilidad": "confiabilidad"}
ESCRITURAS = {"POST", "PUT", "PATCH", "DELETE"}


def _codigo_exito(servicio: str, clave: str) -> int:
    verbo, ruta = clave.split(" ", 1)
    return rutas_completas(CONTRATOS[servicio])[ruta][verbo.lower()]


# Todas las filas de la matriz: (servicio, "VERBO /ruta", ámbito, código de éxito)
FILAS = [
    (servicio, clave, ambito, _codigo_exito(servicio, clave))
    for servicio in sorted(CONTRATOS)
    for clave, ambito in CONTRATOS[servicio].get("ambitos", {}).items()
]
IDS = [f"{s}:{c}" for s, c, _a, _k in FILAS]


@pytest.fixture(scope="module")
def emisor() -> Emisor:
    return Emisor()  # una clave RSA por módulo de pruebas (generarla es lo lento)


def cliente_de(servicio: str, emisor: Emisor) -> TestClient:
    return TestClient(crear_app_segura(servicio, CONTRATOS[servicio], emisor))


def separar(clave: str) -> tuple[str, str]:
    verbo, ruta = clave.split(" ", 1)
    return verbo, ruta.replace("{", "").replace("}", "")  # /x/{sku} -> /x/sku (cualquier valor sirve)


# ---------- El contrato de ámbitos es coherente ----------


@pytest.mark.parametrize("servicio", sorted(CONTRATOS))
def test_los_ambitos_del_contrato_son_validos_y_del_servicio(servicio):
    for clave, ambito in CONTRATOS[servicio]["ambitos"].items():
        assert ambito in AMBITOS_VALIDOS, f"{servicio}: {clave} usa un ámbito que no existe: {ambito}"
        assert ambito.startswith(PREFIJOS[servicio] + ":"), f"{servicio}: {clave} usa el ámbito de otro servicio"
        verbo, ruta = clave.split(" ", 1)
        assert verbo.lower() in rutas_completas(CONTRATOS[servicio])[ruta], f"{clave} no está en las rutas"


@pytest.mark.parametrize("servicio", sorted(CONTRATOS))
def test_toda_escritura_exige_un_ambito(servicio):
    # Regla de la semana 7: las lecturas del catálogo y del BFF pueden ser públicas, pero escribir NUNCA
    for ruta, verbos in rutas_completas(CONTRATOS[servicio]).items():
        for verbo in verbos:
            if verbo.upper() in ESCRITURAS:
                assert f"{verbo.upper()} {ruta}" in CONTRATOS[servicio]["ambitos"], f"{verbo.upper()} {ruta} sin ámbito"


# ---------- La matriz 401 / 403 / 2xx ----------


@pytest.mark.parametrize(("servicio", "clave", "ambito", "codigo"), FILAS, ids=IDS)
def test_sin_token_401_token_sin_ambito_403_con_ambito_2xx(servicio, clave, ambito, codigo, emisor):
    cliente = cliente_de(servicio, emisor)
    verbo, ruta = separar(clave)

    sin_token = cliente.request(verbo, ruta)
    assert sin_token.status_code == 401
    assert sin_token.headers["WWW-Authenticate"].startswith("Bearer")

    token_ajeno = emisor.token(ambitos="otro:ambito")
    ajeno = cliente.request(verbo, ruta, headers={"Authorization": f"Bearer {token_ajeno}"})
    assert ajeno.status_code == 403  # token válido pero el ámbito no alcanza: nunca 401 ni 500
    assert ambito in ajeno.json()["detail"]

    bueno = cliente.request(verbo, ruta, headers={"Authorization": f"Bearer {emisor.token(ambitos=ambito)}"})
    assert bueno.status_code == codigo


@pytest.mark.parametrize("servicio", sorted(CONTRATOS))
def test_las_rutas_de_salud_son_publicas(servicio, emisor):
    cliente = cliente_de(servicio, emisor)
    for ruta in ("/health", "/health/live", "/health/ready"):
        assert cliente.get(ruta).status_code == 200


# ---------- Tokens malos: se rechazan SIEMPRE, aunque traigan el ámbito correcto ----------


def _primera_ruta_protegida(servicio: str) -> tuple[str, str, str]:
    clave, ambito = next(iter(CONTRATOS[servicio]["ambitos"].items()))
    verbo, ruta = separar(clave)
    return verbo, ruta, ambito


@pytest.mark.parametrize("servicio", sorted(CONTRATOS))
@pytest.mark.parametrize("defecto", ["expirado", "audiencia", "emisor", "hs256", "alg_none"])
def test_tokens_invalidos_responden_401(servicio, defecto, emisor):
    verbo, ruta, ambito = _primera_ruta_protegida(servicio)
    tokens = {
        "expirado": emisor.token(ambitos=ambito, expira_en=-10),
        "audiencia": emisor.token(ambitos=ambito, aud="otra-api"),
        "emisor": emisor.token(ambitos=ambito, iss="http://falso"),
        "hs256": emisor.token(ambitos=ambito, algoritmo="HS256"),  # ataque de confusión de algoritmo
        "alg_none": emisor.token_none(ambito),  # token sin firma
    }
    r = cliente_de(servicio, emisor).request(verbo, ruta, headers={"Authorization": f"Bearer {tokens[defecto]}"})
    assert r.status_code == 401
