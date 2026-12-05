"""Servicio 'de referencia' generado desde contratos.yaml, con la seguridad de la semana 7.

Por cada ruta del contrato crea un endpoint que exige su ámbito (o es público si no tiene) y valida
el JWT igual que los servicios reales: RS256 fijado, iss, aud y exp. Sirve para probar la MATRIZ
401 / 403 / 2xx de los seis servicios sin esperar a que A08 publique Keycloak ni a que cada
compañero termine su servicio. Las claves viven solo en memoria (helpers_jwt.Emisor).
"""
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from contrato.verificador import rutas_completas
from helpers_jwt import AUDIENCIA, EMISOR, Emisor


def crear_app_segura(nombre: str, contrato: dict, emisor: Emisor) -> FastAPI:
    app = FastAPI(title=nombre, version="2.0.0")

    # Valida el token y devuelve el conjunto de ámbitos; si algo falla, 401 con WWW-Authenticate
    def ambitos_del_token(request: Request) -> set[str]:
        cabecera = request.headers.get("Authorization", "")
        if not cabecera.startswith("Bearer "):
            raise HTTPException(401, "Falta la cabecera Authorization: Bearer", headers={"WWW-Authenticate": "Bearer"})
        # (otro nombre que "token": el verificador de secretos del docente lo tomaba por una clave)
        jwt_recibido = cabecera.removeprefix("Bearer ")
        try:
            clave = emisor.jwks.get_signing_key_from_jwt(jwt_recibido).key
            datos = jwt.decode(
                jwt_recibido, clave, algorithms=["RS256"], audience=AUDIENCIA, issuer=EMISOR,
                options={"require": ["exp", "iat", "iss", "aud"]},
            )
        except jwt.PyJWTError as exc:
            cabecera_401 = {"WWW-Authenticate": 'Bearer error="invalid_token"'}
            raise HTTPException(401, f"Token invalido: {type(exc).__name__}", headers=cabecera_401) from exc
        return set(datos.get("scope", "").split())

    # Fábrica: cada ruta recibe SU dependencia con SU ámbito
    def exige(ambito: str):
        def verificador(ambitos: set[str] = Depends(ambitos_del_token)) -> None:
            if ambito not in ambitos:
                raise HTTPException(403, f"Se requiere el ambito {ambito}")

        return verificador

    # Respuesta de éxito con el código del contrato (204 no lleva cuerpo)
    def respuesta(codigo: int):
        def manejador() -> Response:
            return Response(status_code=204) if codigo == 204 else JSONResponse({"ok": True}, status_code=codigo)

        return manejador

    for ruta, verbos in rutas_completas(contrato).items():
        for verbo, codigo in verbos.items():
            ambito = contrato.get("ambitos", {}).get(f"{verbo.upper()} {ruta}")
            app.add_api_route(
                ruta, respuesta(codigo), methods=[verbo.upper()], status_code=codigo,
                dependencies=[Depends(exige(ambito))] if ambito else [],
            )
    return app
