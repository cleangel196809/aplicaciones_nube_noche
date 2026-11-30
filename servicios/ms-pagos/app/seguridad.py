"""Validación de tokens JWT emitidos por Keycloak (semana 7).

- La firma se verifica con la clave pública del realm (JWKS), en caché 300 s.
- El algoritmo se FIJA a RS256: lo que declare el token en su cabecera no se
  consulta, así se bloquean los ataques ``alg=none`` y de confusión HS256.
- Se exigen ``exp``, ``iat``, ``iss`` y ``aud``; emisor y audiencia salen de la
  configuración, nunca del código.
"""

from dataclasses import dataclass
from functools import lru_cache

import jwt
from jwt import PyJWKClient

from app.config import get_configuracion


@dataclass(frozen=True, slots=True)
class Usuario:
    """Identidad ya verificada. El resto del servicio nunca ve el token en crudo."""

    sujeto: str  # reclamación «sub»: se guarda en autorizada_por / anulada_por
    cliente: str  # reclamación «azp»: qué aplicación pidió el token
    ambitos: frozenset[str]  # reclamación «scope», separada por espacios


@lru_cache
def _jwks() -> PyJWKClient:
    return PyJWKClient(get_configuracion().jwks_url, lifespan=300)


def verificar_token(token: str) -> Usuario:
    """Devuelve el ``Usuario`` o lanza ``jwt.PyJWTError`` (firma, expiración, emisor...)."""
    cfg = get_configuracion()
    clave = _jwks().get_signing_key_from_jwt(token).key
    datos = jwt.decode(
        token,
        clave,
        algorithms=["RS256"],
        audience=cfg.audiencia,
        issuer=cfg.emisor,
        options={"require": ["exp", "iat", "iss", "aud", "sub"]},
    )
    return Usuario(
        sujeto=datos["sub"],
        cliente=datos.get("azp", ""),
        ambitos=frozenset(datos.get("scope", "").split()),
    )
