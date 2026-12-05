"""Dependencias que FastAPI inyecta en las rutas: configuración, servicios y seguridad."""

# Callable para tipar la fábrica de ámbitos; Annotated para los alias reutilizables
from collections.abc import Callable, Coroutine
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Configuracion, get_configuracion
from app.resiliencia import Mamparo
from app.seguridad import Usuario, verificar_token
from app.servicios.confiabilidad import ServicioConfiabilidad
from app.servicios.escenarios import ServicioEscenarios

# Alias que indica a FastAPI resolver e inyectar la configuración del sistema
ConfigDep = Annotated[Configuracion, Depends(get_configuracion)]

# Los ámbitos del contrato compartido (docs/CONVENCIONES-P2.md): uno para leer y otro para escribir
AMBITO_LEER = "confiabilidad:leer"
AMBITO_ESCRIBIR = "confiabilidad:escribir"


# Función fábrica que construye el servicio de cálculos inyectando la configuración resuelta
def get_servicio(config: ConfigDep) -> ServicioConfiabilidad:
    return ServicioConfiabilidad(config)


# Alias reutilizable que inyecta directamente ServicioConfiabilidad en los endpoints HTTP
ServicioDep = Annotated[ServicioConfiabilidad, Depends(get_servicio)]


# El servicio de escenarios se arma UNA vez en crear_app y vive en app.state (comparte repositorio)
def get_escenarios(request: Request) -> ServicioEscenarios:
    return request.app.state.escenarios


EscenariosDep = Annotated[ServicioEscenarios, Depends(get_escenarios)]


# El mamparo también es uno por aplicación: el semáforo se comparte entre todas las peticiones
def get_mamparo(request: Request) -> Mamparo:
    return request.app.state.mamparo


MamparoDep = Annotated[Mamparo, Depends(get_mamparo)]

# ---------- Seguridad (semana 7) ----------

# auto_error=False: si falta la cabecera NO responde 403 solo; la revisamos nosotros para dar 401
esquema = HTTPBearer(auto_error=False)
Credenciales = Annotated[HTTPAuthorizationCredentials | None, Depends(esquema)]

# Identidad ficticia SOLO para entorno local/test con seguridad_activa=false (en dev/prod no arranca así)
_ANONIMO = Usuario("anonimo", "local", frozenset({"*"}))


async def usuario_actual(cred: Credenciales, config: ConfigDep) -> Usuario:
    """Devuelve el usuario del token o responde 401 con WWW-Authenticate."""
    if not config.seguridad_activa:
        return _ANONIMO
    if cred is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Falta la cabecera Authorization: Bearer",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return verificar_token(cred.credentials, config)
    except jwt.PyJWTError as exc:  # firma, expiración, audiencia, emisor, alg=none, HS256...
        # Solo se dice el TIPO de error: nunca se imprime el token ni se explica de más al atacante
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            f"Token invalido: {type(exc).__name__}",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        ) from exc


UsuarioActual = Annotated[Usuario, Depends(usuario_actual)]


def requiere_ambito(ambito: str) -> Callable[..., Coroutine[Any, Any, Usuario]]:
    """Fábrica de dependencias: la política se declara UNA vez y se reutiliza en cada ruta."""

    async def verificador(usuario: UsuarioActual) -> Usuario:
        # El "*" solo existe con seguridad apagada (local/test); un token real nunca lo trae
        if "*" not in usuario.ambitos and ambito not in usuario.ambitos:
            # 403 = el token es válido pero no alcanza (distinto del 401 = no sé quién eres)
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Se requiere el ambito {ambito}")
        return usuario

    return verificador


# Alias listos para usar en las rutas: una línea por política
Lectura = Annotated[Usuario, Depends(requiere_ambito(AMBITO_LEER))]
Escritura = Annotated[Usuario, Depends(requiere_ambito(AMBITO_ESCRIBIR))]
