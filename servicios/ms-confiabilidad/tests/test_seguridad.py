"""Pruebas de seguridad (criterio D5): 401, 403 y 2xx con tokens de helpers_jwt, sin Keycloak."""
import pytest
from pydantic import ValidationError

from app.config import Configuracion
from tests.conftest import auth, cuerpo_escenario

URL = "/api/v1/escenarios"


def test_sin_token_401_con_www_authenticate(cliente):
    r = cliente.post(URL, json=cuerpo_escenario())
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"].startswith("Bearer")
    assert "detail" in r.json()


def test_ambito_insuficiente_403_nunca_401_ni_500(cliente, emisor):
    # Token válido pero solo con leer: escribir NO alcanza
    r = cliente.post(URL, json=cuerpo_escenario(), headers=auth(emisor.token(ambitos="confiabilidad:leer")))
    assert r.status_code == 403
    assert r.json()["detail"] == "Se requiere el ambito confiabilidad:escribir"


def test_ambito_correcto_201(cliente, emisor):
    r = cliente.post(URL, json=cuerpo_escenario(), headers=auth(emisor.token(ambitos="confiabilidad:escribir")))
    assert r.status_code == 201 and r.headers["Location"].endswith("/1")


@pytest.mark.parametrize("metodo", ["put", "patch", "delete"])
def test_toda_escritura_exige_escribir(cliente, emisor, metodo):
    solo_leer = auth(emisor.token(ambitos="confiabilidad:leer"))
    r = cliente.request(metodo.upper(), f"{URL}/1", json=cuerpo_escenario() if metodo != "delete" else None,
                        headers=solo_leer)
    assert r.status_code == 403


def test_leer_exige_ambito_leer_y_un_token_de_escribir_no_lo_reemplaza(cliente, emisor):
    assert cliente.get(URL).status_code == 401
    solo_escribir = auth(emisor.token(ambitos="confiabilidad:escribir"))
    assert cliente.get(URL, headers=solo_escribir).status_code == 403  # un ámbito no implica el otro
    assert cliente.get(URL, headers=auth(emisor.token(ambitos="confiabilidad:leer"))).status_code == 200


@pytest.mark.parametrize(
    ("metodo", "ruta", "cuerpo"),
    [
        ("post", "/api/v1/disponibilidad/serie", {"servicios": [{"nombre": "x", "disponibilidad": 0.9}]}),
        ("post", "/api/v1/presupuesto-error", {"slo": 0.99}),
        ("get", "/api/v1/disponibilidad/mttr?mtbf_horas=10&mttr_horas=1", None),
    ],
)
def test_los_calculos_exigen_confiabilidad_leer(cliente, emisor, metodo, ruta, cuerpo):
    peticion = getattr(cliente, metodo)
    args = {"json": cuerpo} if cuerpo is not None else {}
    assert peticion(ruta, **args).status_code == 401
    assert peticion(ruta, headers=auth(emisor.token(ambitos="otro:ambito")), **args).status_code == 403
    assert peticion(ruta, headers=auth(emisor.token(ambitos="confiabilidad:leer")), **args).status_code == 200


@pytest.mark.parametrize("kw", [{"expira_en": -10}, {"aud": "otra-api"}, {"iss": "http://falso"}])
def test_token_expirado_audiencia_o_emisor_erroneos_401(cliente, emisor, kw):
    r = cliente.get(URL, headers=auth(emisor.token(ambitos="confiabilidad:leer", **kw)))
    assert r.status_code == 401
    assert "WWW-Authenticate" in r.headers


def test_confusion_de_algoritmo_hs256_rechazada(cliente, emisor):
    r = cliente.get(URL, headers=auth(emisor.token(ambitos="confiabilidad:leer", algoritmo="HS256")))
    assert r.status_code == 401


def test_alg_none_rechazado(cliente, emisor):
    assert cliente.get(URL, headers=auth(emisor.token_none("confiabilidad:leer"))).status_code == 401


def test_token_basura_401_nunca_500(cliente):
    assert cliente.get(URL, headers=auth("esto-no-es-un-jwt")).status_code == 401


def test_health_y_metrics_son_publicos(cliente):
    for ruta in ("/health", "/health/live", "/health/ready", "/metrics"):
        assert cliente.get(ruta).status_code == 200, ruta


def test_seguridad_no_se_puede_apagar_en_dev_ni_prod():
    # Falla temprano: el servicio ni siquiera arranca con esa configuración
    for entorno in ("dev", "prod"):
        with pytest.raises(ValidationError):
            Configuracion(entorno=entorno, seguridad_activa=False)
    # En local y test sí se permite (desarrollo sin Keycloak)
    assert Configuracion(entorno="local", seguridad_activa=False).seguridad_activa is False
