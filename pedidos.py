from functools import lru_cache
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from app.config import get_configuracion
from app.esquemas import PedidoActualizar, PedidoEntrada, PedidoSalida
from app.orquestador import OrquestadorPedidos

router = APIRouter(prefix="/api/v1/pedidos", tags=["pedidos"])
esquema_bearer = HTTPBearer(auto_error=False)
Credenciales = Annotated[HTTPAuthorizationCredentials | None, Depends(esquema_bearer)]


@lru_cache
def _jwks(url: str) -> PyJWKClient:
    return PyJWKClient(url, lifespan=300)


def _validar_jwt(token: str) -> tuple[str, set[str]]:
    cfg = get_configuracion()
    clave = _jwks(cfg.jwks_url).get_signing_key_from_jwt(token).key
    datos = jwt.decode(
        token,
        clave,
        algorithms=["RS256"],
        audience=cfg.audiencia,
        issuer=cfg.emisor,
        options={"require": ["exp", "iat", "iss", "aud"]},
    )
    return str(datos["sub"]), set(datos.get("scope", "").split())


async def usuario_actual(cred: Credenciales) -> tuple[str, set[str]]:
    cfg = get_configuracion()
    if not cfg.seguridad_activa:
        return "usuario-local", {"*"}
    if cred is None or not cred.credentials:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Falta Authorization: Bearer",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return _validar_jwt(cred.credentials)
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            f"Token invalido: {type(exc).__name__}",
            headers={"WWW-Authenticate": 'Bearer error="invalid_token"'},
        ) from exc


def exigir_ambito(ambito: str):
    async def _verificar(usuario: Annotated[tuple[str, set[str]], Depends(usuario_actual)]) -> tuple[str, set[str]]:
        sub, ambitos = usuario
        if "*" not in ambitos and ambito not in ambitos:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Se requiere el ambito {ambito}")
        return sub, ambitos

    return _verificar


def _orquestador(request: Request) -> OrquestadorPedidos:
    return request.app.state.orquestador


@router.post("", response_model=PedidoSalida, status_code=201)
async def crear(
    datos: PedidoEntrada,
    request: Request,
    response: Response,
    usuario: Annotated[tuple[str, set[str]], Depends(exigir_ambito("pedidos:crear"))],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
):
    if not idempotency_key:
        raise HTTPException(422, "Falta cabecera Idempotency-Key")
    sub, _ = usuario
    req_id = request.headers.get("X-Request-Id", "")
    pedido = await _orquestador(request).crear_pedido(
        datos,
        idempotency_key=idempotency_key,
        autorizacion=authorization,
        sujeto=sub,
        request_id=req_id,
    )
    response.headers["Location"] = f"/api/v1/pedidos/{pedido.id}"
    return pedido


@router.get("", response_model=list[PedidoSalida])
async def listar(
    request: Request,
    response: Response,
    _usuario: Annotated[tuple[str, set[str]], Depends(exigir_ambito("pedidos:leer"))],
    estado: str | None = None,
    limite: int = Query(20, ge=1),
    desplazamiento: int = Query(0, ge=0),
):
    cfg = get_configuracion()
    if limite > cfg.pagina_tamano_maximo:
        raise HTTPException(422, f"limite supera {cfg.pagina_tamano_maximo}")
    items, total = _orquestador(request).listar(estado, limite, desplazamiento)
    response.headers["X-Total-Count"] = str(total)
    return items


@router.get("/{pedido_id}", response_model=PedidoSalida)
async def obtener(
    pedido_id: str,
    request: Request,
    _usuario: Annotated[tuple[str, set[str]], Depends(exigir_ambito("pedidos:leer"))],
):
    return _orquestador(request).obtener(pedido_id)


@router.patch("/{pedido_id}", response_model=PedidoSalida)
async def parchear(
    pedido_id: str,
    datos: PedidoActualizar,
    request: Request,
    _usuario: Annotated[tuple[str, set[str]], Depends(exigir_ambito("pedidos:crear"))],
):
    return _orquestador(request).actualizar_nota(pedido_id, datos)


@router.put("/{pedido_id}/cancelacion", response_model=PedidoSalida)
async def cancelar(
    pedido_id: str,
    request: Request,
    usuario: Annotated[tuple[str, set[str]], Depends(exigir_ambito("pedidos:cancelar"))],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
):
    sub, _ = usuario
    req_id = request.headers.get("X-Request-Id", "")
    return await _orquestador(request).cancelar_pedido(pedido_id, autorizacion=authorization, sujeto=sub, request_id=req_id)


@router.delete("/{pedido_id}", status_code=204)
async def eliminar(
    pedido_id: str,
    request: Request,
    _usuario: Annotated[tuple[str, set[str]], Depends(exigir_ambito("pedidos:cancelar"))],
):
    _orquestador(request).eliminar(pedido_id)
    return Response(status_code=204)
