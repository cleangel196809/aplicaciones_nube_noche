from dataclasses import dataclass
from functools import lru_cache

import jwt
from jwt import PyJWKClient

from app.config import get_configuracion


@dataclass(frozen=True, slots=True)
class Usuario:
    sujeto: str
    cliente: str
    ambitos: frozenset[str]


@lru_cache
def _jwks() -> PyJWKClient:
    return PyJWKClient(get_configuracion().jwks_url, lifespan=300)


def verificar_token(token: str) -> Usuario:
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
