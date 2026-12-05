"""Emisor de tokens que imita a Keycloak (servicio `keycloak`, puerto 8090).

Keycloak es de A08. Mientras llega, este simulador publica las MISMAS rutas que usan los
servicios (JWKS y token) y firma con RS256, emisor http://keycloak:8090/realms/mercadoandino y
audiencia mercadoandino-api. Así los servicios validan igual que con el Keycloak real.

- La llave privada nace en memoria al arrancar y muere con el pod: nunca está en el repositorio
  ni en la imagen. Los servicios solo ven la pública (JWKS).
- Las contraseñas de los usuarios de prueba y los secretos de los clientes llegan por variables
  de entorno desde el Secret `keycloak-secret`, que se genera al desplegar. Vacío = deshabilitado.
"""

import hashlib
import hmac
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import Field
from pydantic_settings import SettingsConfigDict

from simulador.comun import ConfiguracionComun, crear_base

CLIENTE_WEB = "app-web"  # cliente público con el que los usuarios piden token (password grant)
ESQUEMA = "Bearer"  # tipo de token de OAuth 2.0 (RFC 6750): no es ninguna contraseña


class Configuracion(ConfiguracionComun):
    model_config = SettingsConfigDict(env_prefix="KEYCLOAK_", extra="ignore")
    reino: str = "mercadoandino"
    duracion_token_segundos: int = Field(default=300, ge=30, le=3600)
    # Credenciales de prueba: llegan del Secret keycloak-secret (scripts/crear_secretos.sh)
    clave_ana_cliente: str = ""
    clave_pablo_sinambito: str = ""
    clave_olga_operadora: str = ""
    secreto_ms_pedidos: str = ""
    secreto_ms_pagos: str = ""
    secreto_bff_web: str = ""


@dataclass(frozen=True)
class Cuenta:
    nombre: str
    campo_credencial: str  # qué campo de la configuración trae su contraseña o secreto
    ambitos: str


# Usuarios de prueba (password grant). pablo.sinambito existe para probar el 403.
USUARIOS = {
    c.nombre: c
    for c in (
        Cuenta("ana.cliente", "clave_ana_cliente", "pedidos:crear pedidos:leer pedidos:cancelar"),
        Cuenta("pablo.sinambito", "clave_pablo_sinambito", ""),
        Cuenta(
            "olga.operadora",
            "clave_olga_operadora",
            "catalogo:escribir catalogo:eliminar inventario:leer inventario:ajustar pagos:leer pagos:anular "
            "pedidos:leer confiabilidad:leer confiabilidad:escribir",
        ),
    )
}

# Cuentas de servicio (client_credentials): cada una con lo mínimo que necesita
CLIENTES = {
    c.nombre: c
    for c in (
        Cuenta("ms-pedidos", "secreto_ms_pedidos", "inventario:leer inventario:reservar pagos:autorizar pagos:anular"),
        Cuenta("ms-pagos", "secreto_ms_pagos", "inventario:leer"),
        Cuenta("bff-web", "secreto_bff_web", "inventario:leer"),
    )
}


class LlaveFirma:
    """Par RSA de 2048 bits. El `kid` sale de la llave pública: si el pod se reinicia, cambia."""

    def __init__(self) -> None:
        self._privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.publica = self._privada.public_key()
        huella = hashlib.sha256(str(self.publica.public_numbers().n).encode()).hexdigest()
        self.kid = f"sim-{huella[:16]}"

    def firmar(self, carga: dict[str, Any]) -> str:
        return jwt.encode(carga, self._privada, algorithm="RS256", headers={"kid": self.kid})

    def jwk(self) -> dict[str, Any]:
        clave = dict(jwt.algorithms.RSAAlgorithm.to_jwk(self.publica, as_dict=True))
        return {**clave, "kid": self.kid, "use": "sig", "alg": "RS256"}


@dataclass(frozen=True)
class _ClaveFirma:
    key: Any


class JwksLocal:
    """Hace lo mismo que PyJWKClient pero con la llave en memoria (pruebas sin red)."""

    def __init__(self, llave: LlaveFirma) -> None:
        self._llave = llave

    def get_signing_key_from_jwt(self, token: str) -> _ClaveFirma:
        if jwt.get_unverified_header(token).get("kid") != self._llave.kid:
            raise jwt.PyJWKClientError("Ninguna llave del JWKS coincide con el kid del token")
        return _ClaveFirma(self._llave.publica)


def _error_oauth(estado: int, codigo: str, descripcion: str) -> JSONResponse:
    # Formato de error de OAuth 2.0 (RFC 6749 §5.2), igual que Keycloak
    return JSONResponse({"error": codigo, "error_description": descripcion}, status_code=estado)


def crear_app(
    config: Configuracion | None = None,
    llave: LlaveFirma | None = None,
    reloj: Callable[[], float] = time.time,
    **opciones: Any,
) -> FastAPI:
    config = config or Configuracion()
    llave = llave or LlaveFirma()
    app = crear_base("keycloak", "Emisor de tokens", config, **opciones)
    base = f"/realms/{config.reino}"
    url_publica = config.emisor  # el iss que validan los servicios

    def credencial_valida(cuenta: Cuenta, recibida: str) -> bool:
        esperada = str(getattr(config, cuenta.campo_credencial))
        # Vacía = cuenta deshabilitada. compare_digest: tarda lo mismo acierte o no (sin pistas por tiempo)
        return bool(esperada) and hmac.compare_digest(esperada.encode(), recibida.encode())

    def emitir(sujeto: str, cliente: str, ambitos: str, usuario: str | None) -> dict[str, Any]:
        ahora = int(reloj())
        carga: dict[str, Any] = {
            "iss": url_publica,
            "aud": config.audiencia,
            "sub": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{url_publica}/{sujeto}")),  # estable por cuenta
            "azp": cliente,
            "scope": ambitos,
            "iat": ahora,
            "exp": ahora + config.duracion_token_segundos,
            "jti": str(uuid.uuid4()),
            "typ": ESQUEMA,
        }
        if usuario is not None:
            carga["preferred_username"] = usuario
        return {
            "access_token": llave.firmar(carga),
            "token_type": ESQUEMA,
            "expires_in": config.duracion_token_segundos,
            "scope": ambitos,
        }

    @app.get(f"{base}/.well-known/openid-configuration", tags=["oidc"])
    def descubrimiento() -> dict[str, Any]:
        return {
            "issuer": url_publica,
            "jwks_uri": f"{url_publica}/protocol/openid-connect/certs",
            "token_endpoint": f"{url_publica}/protocol/openid-connect/token",
            "grant_types_supported": ["password", "client_credentials"],
            "id_token_signing_alg_values_supported": ["RS256"],
        }

    @app.get(f"{base}/protocol/openid-connect/certs", tags=["oidc"])
    def certificados() -> dict[str, Any]:
        return {"keys": [llave.jwk()]}  # SOLO la parte pública

    @app.post(f"{base}/protocol/openid-connect/token", tags=["oidc"])
    async def token(request: Request) -> JSONResponse:
        # El cuerpo llega como formulario (application/x-www-form-urlencoded), igual que en Keycloak
        campos = {k: v[0] for k, v in parse_qs((await request.body()).decode("utf-8", "replace")).items()}
        tipo = campos.get("grant_type", "")
        if tipo == "password":
            if campos.get("client_id") != CLIENTE_WEB:
                return _error_oauth(401, "invalid_client", "Cliente desconocido")
            cuenta = USUARIOS.get(campos.get("username", ""))
            if cuenta is None or not credencial_valida(cuenta, campos.get("password", "")):
                return _error_oauth(401, "invalid_grant", "Usuario o contrasena invalidos")
            return JSONResponse(emitir(cuenta.nombre, CLIENTE_WEB, cuenta.ambitos, cuenta.nombre))
        if tipo == "client_credentials":
            cuenta = CLIENTES.get(campos.get("client_id", ""))
            if cuenta is None or not credencial_valida(cuenta, campos.get("client_secret", "")):
                return _error_oauth(401, "invalid_client", "Cliente o secreto invalidos")
            return JSONResponse(emitir(cuenta.nombre, cuenta.nombre, cuenta.ambitos, None))
        return _error_oauth(400, "unsupported_grant_type", "Solo password y client_credentials")

    return app
