from collections.abc import Callable
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import get_configuracion
from app.seguridad import Usuario, verificar_token

esquema = HTTPBearer(auto_error=False)
Credenciales = Annotated[HTTPAuthorizationCredentials | None, Depends(esquema)]

_ANONIMO = Usuario("anonimo", "local", frozenset({"*"}))


def usuario_actual(cred: Credenciales) -> Usuario:
    if not get_configuracion().seguridad_activa:
        return _ANONIMO
    if cred is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Falta la cabecera Authorization: Bearer",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return verificar_token(cred.credentials)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            f"Token invalido: {type(exc).__name__}",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        ) from exc


UsuarioActual = Annotated[Usuario, Depends(usuario_actual)]


def requiere_ambito(ambito: str) -> Callable[..., Usuario]:
    def verificador(usuario: UsuarioActual) -> Usuario:
        if "*" not in usuario.ambitos and ambito not in usuario.ambitos:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, f"Se requiere el ambito {ambito}"
            )
        return usuario

    return verificador


Escritura = Annotated[Usuario, Depends(requiere_ambito("catalogo:escribir"))]
Eliminacion = Annotated[Usuario, Depends(requiere_ambito("catalogo:eliminar"))]
