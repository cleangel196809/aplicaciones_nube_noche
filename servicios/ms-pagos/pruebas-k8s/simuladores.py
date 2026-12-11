"""Dobles de prueba para el clúster kind: catálogo, inventario y un emisor de tokens.

NO es parte de ms-pagos ni de su imagen: sirve para desplegar ms-pagos en kind
mientras los servicios reales de los compañeros (A01, A02, A08) no estén en main.
El rol sale de la variable ROL:

- ``catalogo``   GET /api/v1/productos/{sku}
- ``inventario`` GET /api/v1/existencias/{sku} (exige Authorization, como el real)
- ``emisor``     GET /jwks y POST /token: firma JWT RS256 como Keycloak (solo pruebas)
"""

import os
import time
from typing import Any

import jwt
import uvicorn
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, HTTPException, Request
from jwt.algorithms import RSAAlgorithm

PRODUCTOS = {
    "CAF-001": ("Café Huila 500g", "38500.00", 100),
    "PAN-001": ("Panela en bloque 1kg", "6200.00", 50),
    "CHO-001": ("Chocolate de mesa 500g", "14900.00", 30),
}
ROL = os.environ.get("ROL", "catalogo")
EMISOR = os.environ.get("EMISOR", "http://emisor-pruebas")
AUDIENCIA = "mercadoandino-api"

app = FastAPI(title=f"simulador {ROL}")


@app.get("/health/live")
@app.get("/health/ready")
def salud() -> dict[str, str]:
    return {"estado": "activo", "rol": ROL}


if ROL == "catalogo":

    @app.get("/api/v1/productos/{sku}")
    def producto(sku: str) -> dict[str, str]:
        if sku not in PRODUCTOS:
            raise HTTPException(404, f"No existe el producto con SKU {sku}")
        nombre, precio, _ = PRODUCTOS[sku]
        return {"sku": sku, "nombre": nombre, "precio": precio}

elif ROL == "inventario":

    @app.get("/api/v1/existencias/{sku}")
    def existencia(sku: str, request: Request) -> dict[str, Any]:
        if not request.headers.get("authorization", "").startswith("Bearer "):
            raise HTTPException(401, "Falta el token")  # ms-pagos debe propagarlo
        if sku not in PRODUCTOS:
            raise HTTPException(404, f"No existe el producto con SKU {sku}")
        return {"sku": sku, "disponible": PRODUCTOS[sku][2]}

elif ROL == "emisor":
    _privada = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    _jwk = RSAAlgorithm.to_jwk(_privada.public_key(), as_dict=True)
    _jwk.update({"kid": "pruebas-1", "use": "sig", "alg": "RS256"})

    @app.get("/jwks")
    def jwks() -> dict[str, Any]:
        return {"keys": [_jwk]}

    @app.post("/token")
    def token(ambitos: str = "", sub: str = "ana.cliente") -> dict[str, str]:
        ahora = int(time.time())
        carga = {
            "sub": sub,
            "scope": ambitos,
            "iss": EMISOR,
            "aud": AUDIENCIA,
            "iat": ahora,
            "exp": ahora + 900,
        }
        firmado = jwt.encode(carga, _privada, algorithm="RS256", headers={"kid": "pruebas-1"})
        return {"access_token": firmado}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PUERTO", "8000")))  # noqa: S104
