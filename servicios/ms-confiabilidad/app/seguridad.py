"""Validación de tokens JWT (semana 7). Sin bibliotecas 'mágicas': PyJWT y nada más."""

# dataclass para la identidad ya verificada; lru_cache para reutilizar el cliente JWKS
from dataclasses import dataclass
from functools import lru_cache

import jwt

# PyJWKClient descarga (y guarda en caché) las claves PÚBLICAS que publica Keycloak
from jwt import PyJWKClient

from app.config import Configuracion


@dataclass(frozen=True, slots=True)
class Usuario:
    """Identidad ya verificada. El resto del servicio nunca ve el token en crudo."""

    sujeto: str  # claim `sub`: quién es (esto es lo que queda en el registro de cada escritura)
    cliente: str  # claim `azp`: qué aplicación pidió el token
    ambitos: frozenset[str]  # claim `scope` partido por espacios: qué puede hacer


@lru_cache
def _jwks(jwks_url: str) -> PyJWKClient:
    """Un cliente JWKS por URL. lifespan=300: refresca las claves cada 5 minutos, no en cada petición."""
    return PyJWKClient(jwks_url, lifespan=300)


def verificar_token(token: str, config: Configuracion) -> Usuario:
    """Valida firma, emisor, audiencia y expiración. Lanza jwt.PyJWTError si algo falla."""
    # La clave se busca por el `kid` del token en el JWKS: NO se copia ninguna clave al repositorio
    clave = _jwks(config.jwks_url).get_signing_key_from_jwt(token).key
    datos = jwt.decode(
        token,
        clave,
        algorithms=["RS256"],  # fijado por nosotros: el `alg` que declara el token NO se consulta
        audience=config.audiencia,  # el token debe ser para ESTA API
        issuer=config.emisor,  # y haberlo emitido NUESTRO Keycloak
        options={"require": ["exp", "iat", "iss", "aud"]},  # un token sin estas claims se rechaza
    )
    return Usuario(
        sujeto=datos["sub"],
        cliente=datos.get("azp", ""),
        ambitos=frozenset(datos.get("scope", "").split()),
    )
