import time
from dataclasses import dataclass

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

EMISOR = "http://localhost:8090/realms/mercadoandino"
AUDIENCIA = "mercadoandino-api"


@dataclass
class ClaveFalsa:
    key: object


class JWKSFalso:
    def __init__(self, clave_publica) -> None:
        self._clave = ClaveFalsa(clave_publica)

    def get_signing_key_from_jwt(self, _token: str) -> ClaveFalsa:
        return self._clave


class Emisor:
    def __init__(self) -> None:
        self._privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.jwks = JWKSFalso(self._privada.public_key())

    def token(
        self,
        *,
        ambitos: str = "",
        sub: str = "usuario-prueba",
        aud: str = AUDIENCIA,
        iss: str = EMISOR,
        expira_en: int = 300,
        algoritmo: str = "RS256",
    ) -> str:
        ahora = int(time.time())
        carga = {
            "sub": sub,
            "azp": "cliente-pruebas",
            "scope": ambitos,
            "iss": iss,
            "aud": aud,
            "iat": ahora,
            "exp": ahora + expira_en,
        }
        if algoritmo == "RS256":
            return jwt.encode(
                carga, self._privada, algorithm="RS256", headers={"kid": "k1"}
            )
        if algoritmo == "HS256":
            return jwt.encode(
                carga, "secreto-compartido-de-32-bytes-minimo!!", algorithm="HS256"
            )
        raise ValueError(algoritmo)

    def token_none(self, ambitos: str = "") -> str:
        ahora = int(time.time())
        return jwt.encode(
            {
                "sub": "x",
                "scope": ambitos,
                "iss": EMISOR,
                "aud": AUDIENCIA,
                "iat": ahora,
                "exp": ahora + 300,
            },
            key=None,
            algorithm="none",
        )
