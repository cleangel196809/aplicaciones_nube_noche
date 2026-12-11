"""Alias de inyección de dependencias con ``Annotated``: autenticación,
autorización por ámbito, mamparo y armado del caso de uso."""

from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated

import httpx
import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.clientes.base import Dependencia
from app.clientes.catalogo import ClienteCatalogo
from app.clientes.inventario import ClienteInventario
from app.config import Configuracion, get_configuracion
from app.seguridad import Usuario, verificar_token
from app.servicios.autorizaciones import ServicioAutorizaciones

ConfigDep = Annotated[Configuracion, Depends(get_configuracion)]


def obtener_http(request: Request) -> httpx.AsyncClient:
    """Devuelve el único cliente HTTP creado en el lifespan (nunca uno por petición)."""
    return request.app.state.http


HttpDep = Annotated[httpx.AsyncClient, Depends(obtener_http)]

# --- Autenticación y autorización (semana 7) -----------------------------------

esquema = HTTPBearer(auto_error=False)
Credenciales = Annotated[HTTPAuthorizationCredentials | None, Depends(esquema)]

# Identidad ficticia SOLO para local/test con seguridad_activa=false (config lo impide en dev/prod).
_ANONIMO = Usuario("anonimo", "local", frozenset({"*"}))


async def usuario_actual(cred: Credenciales, config: ConfigDep) -> Usuario:
    if not config.seguridad_activa:
        return _ANONIMO
    if cred is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Falta la cabecera Authorization: Bearer",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return verificar_token(cred.credentials)
    except jwt.PyJWTError as exc:  # firma, expiración, audiencia, emisor, algoritmo...
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            f"Token invalido: {type(exc).__name__}",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        ) from exc


UsuarioActual = Annotated[Usuario, Depends(usuario_actual)]


def requiere_ambito(ambito: str) -> Callable[..., Awaitable[Usuario]]:
    """Fábrica de dependencias: la política se declara UNA vez y se reutiliza.

    401 = no sé quién eres (sin token o token inválido).
    403 = sé quién eres, pero no tienes este permiso.
    """

    async def verificador(usuario: UsuarioActual) -> Usuario:
        if "*" not in usuario.ambitos and ambito not in usuario.ambitos:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Se requiere el ambito {ambito}")
        return usuario

    return verificador


PuedeAutorizar = Annotated[Usuario, Depends(requiere_ambito("pagos:autorizar"))]
PuedeLeer = Annotated[Usuario, Depends(requiere_ambito("pagos:leer"))]
PuedeAnular = Annotated[Usuario, Depends(requiere_ambito("pagos:anular"))]

# Cabecera original del usuario, para reenviarla a ms-inventario (propagación).
CabeceraAutorizacion = Annotated[str | None, Header(alias="Authorization", include_in_schema=False)]

# --- Mamparo ------------------------------------------------------------------


async def mamparo_autorizaciones(request: Request) -> AsyncIterator[None]:
    """Limita las autorizaciones simultáneas; si está lleno → 503 + Retry-After."""
    async with request.app.state.mamparo:
        yield


Mamparo = Depends(mamparo_autorizaciones)

# --- Caso de uso --------------------------------------------------------------


def obtener_servicio(
    request: Request, http: HttpDep, config: ConfigDep, autorizacion: CabeceraAutorizacion = None
) -> ServicioAutorizaciones:
    """Arma el caso de uso con el cliente HTTP compartido, un cortocircuito por
    dependencia (vive en ``app.state``) y las URL de la configuración."""
    presupuesto = config.timeout_read  # el reintento cabe en el timeout de quien nos llama

    def dependencia(nombre: str, url: str) -> Dependencia:
        return Dependencia(
            nombre=nombre,
            http=http,
            url_base=url,
            breaker=request.app.state.breakers[nombre],
            intentos=config.reintentos_max,
            presupuesto_segundos=presupuesto,
        )

    return ServicioAutorizaciones(
        catalogo=ClienteCatalogo(dependencia("ms-catalogo", config.url_catalogo)),
        inventario=ClienteInventario(
            dependencia("ms-inventario", config.url_inventario), autorizacion
        ),
        repositorio=request.app.state.repositorio,
        idempotencia=request.app.state.idempotencia,
        monto_maximo=config.monto_maximo,
        pagina_tamano_maximo=config.pagina_tamano_maximo,
    )


ServicioDep = Annotated[ServicioAutorizaciones, Depends(obtener_servicio)]
