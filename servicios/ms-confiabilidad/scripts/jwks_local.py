"""Emulador MÍNIMO de Keycloak para sacar evidencias SIN docker (solo desarrollo local).

Hace dos cosas, igual que el realm `mercadoandino`:
  1. Publica las claves públicas en /realms/mercadoandino/protocol/openid-connect/certs (JWKS).
  2. Entrega tokens RS256 firmados en /token/<perfil> con los perfiles del contrato compartido
     (cliente, operador, admin), con iss, aud, exp y scope reales.

El servicio NO sabe que es un emulador: valida firma, emisor, audiencia y expiración exactamente
como lo haría con Keycloak. La clave RSA nace al arrancar y muere al apagar: no se guarda nada.

Uso:
    uv run python scripts/jwks_local.py            # escucha en http://localhost:8090
    curl http://localhost:8090/token/operador       # imprime un token
"""

import base64
import json
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

EMISOR = "http://localhost:8090/realms/mercadoandino"
AUDIENCIA = "mercadoandino-api"
PUERTO = 8090

# Ámbitos de ms-confiabilidad por perfil (docs/CONVENCIONES-P2.md §1; el resto de ámbitos no importa aquí)
PERFILES = {
    "cliente": ("ana.cliente", "pedidos:crear pedidos:leer pedidos:cancelar"),
    "operador": ("omar.operador", "confiabilidad:leer confiabilidad:escribir"),
    "admin": ("admin.mercado", "confiabilidad:leer confiabilidad:escribir catalogo:escribir catalogo:eliminar"),
    "solo-leer": ("lucia.lectora", "confiabilidad:leer"),
}

_privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _b64(numero: int) -> str:
    """Un entero grande en base64url sin relleno, como exige el formato JWK."""
    crudo = numero.to_bytes((numero.bit_length() + 7) // 8, "big")
    return base64.urlsafe_b64encode(crudo).rstrip(b"=").decode()


def jwks() -> dict:
    numeros = _privada.public_key().public_numbers()
    return {
        "keys": [
            {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": "local-1", "n": _b64(numeros.n), "e": _b64(numeros.e)}
        ]
    }


def token(perfil: str, expira_en: int = 3600) -> str:
    sujeto, ambitos = PERFILES[perfil]
    ahora = int(time.time())
    carga = {
        "sub": sujeto,
        "azp": "mercadoandino-movil",
        "scope": ambitos,
        "iss": EMISOR,
        "aud": AUDIENCIA,
        "iat": ahora,
        "exp": ahora + expira_en,
    }
    return jwt.encode(carga, _privada, algorithm="RS256", headers={"kid": "local-1"})


class Manejador(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - el nombre lo exige http.server
        if self.path == "/realms/mercadoandino/protocol/openid-connect/certs":
            cuerpo, estado = json.dumps(jwks()), 200
        elif self.path.startswith("/token/") and self.path.split("/")[2] in PERFILES:
            cuerpo, estado = token(self.path.split("/")[2]), 200
        elif self.path == "/token/expirado":
            cuerpo, estado = token("operador", expira_en=-60), 200
        else:
            cuerpo, estado = "no existe", 404
        self.send_response(estado)
        self.end_headers()
        self.wfile.write(cuerpo.encode())

    def log_message(self, *_args) -> None:  # silencia el registro de cada petición
        pass


if __name__ == "__main__":
    print(f"JWKS local en http://localhost:{PUERTO}/realms/mercadoandino/protocol/openid-connect/certs", flush=True)
    HTTPServer(("127.0.0.1", PUERTO), Manejador).serve_forever()
