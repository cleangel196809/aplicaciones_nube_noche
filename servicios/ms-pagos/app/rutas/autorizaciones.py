"""Rutas de autorizaciones. Solo traducen HTTP ↔ caso de uso."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse

from app.dependencias import Mamparo, PuedeAnular, PuedeAutorizar, PuedeLeer, ServicioDep
from app.dominio import Autorizacion, EstadoAutorizacion
from app.esquemas import AutorizacionCrear, AutorizacionRespuesta, EstadoTexto, EventoRespuesta
from app.servicios.autorizaciones import SolicitudAutorizacion

router = APIRouter(prefix="/api/v1/autorizaciones", tags=["autorizaciones"])

# Tope del contrato para ``limite``: lo que el OpenAPI promete es lo que se acepta.
PAGINA_MAXIMA = 100

ERRORES_SEGURIDAD: dict[int | str, dict[str, Any]] = {
    401: {"description": "Falta el token o es inválido (cabecera WWW-Authenticate)"},
    403: {"description": "El token no tiene el ámbito requerido"},
}

ERRORES_POST: dict[int | str, dict[str, Any]] = {
    **ERRORES_SEGURIDAD,
    400: {"description": "El cuerpo no es JSON válido"},
    402: {"description": "Pago rechazado (total mayor que PAGOS_MONTO_MAXIMO)"},
    404: {"description": "No existe el producto"},
    409: {"description": "Stock insuficiente, o la misma Idempotency-Key está en curso"},
    502: {"description": "Una dependencia respondió mal"},
    503: {"description": "Dependencia no disponible o circuito abierto (Retry-After)"},
    504: {"description": "Una dependencia no respondió a tiempo"},
}


def a_respuesta(a: Autorizacion) -> AutorizacionRespuesta:
    return AutorizacionRespuesta(
        autorizacion_id=a.autorizacion_id,
        sku=a.sku,
        unidades=a.unidades,
        total=a.total,
        medio_pago=a.medio_pago,
        reserva_id=a.reserva_id,
        estado=a.estado.value,
        creada_en=a.creada_en,
    )


@router.post(
    "",
    response_model=AutorizacionRespuesta,
    status_code=status.HTTP_201_CREATED,
    responses=ERRORES_POST,
    dependencies=[Mamparo],
)
async def autorizar(
    datos: AutorizacionCrear,
    servicio: ServicioDep,
    usuario: PuedeAutorizar,
    response: Response,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> AutorizacionRespuesta:
    resultado = await servicio.autorizar(
        SolicitudAutorizacion(
            sku=datos.sku,
            unidades=datos.unidades,
            medio_pago=datos.medio_pago,
            reserva_id=datos.reserva_id,
        ),
        clave_idempotencia=idempotency_key,
        sub=usuario.sujeto,  # autorizada_por
    )
    autorizacion = resultado.autorizacion
    response.headers["Location"] = f"/api/v1/autorizaciones/{autorizacion.autorizacion_id}"
    if resultado.repetida:
        response.headers["Idempotent-Replayed"] = "true"
    return a_respuesta(autorizacion)


PARAMETROS_LISTADO = frozenset({"estado", "sku", "limite", "desplazamiento"})


def solo_parametros_conocidos(request: Request) -> None:
    """Un parámetro desconocido (``?limit=5`` en vez de ``?limite=5``) es un error del
    cliente: se responde 422 en lugar de ignorarlo en silencio (hallazgo de Schemathesis)."""
    desconocidos = set(request.query_params) - PARAMETROS_LISTADO
    if desconocidos:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Parametros desconocidos: {sorted(desconocidos)}",
        )


@router.get(
    "",
    response_model=list[AutorizacionRespuesta],
    responses={**ERRORES_SEGURIDAD, 422: {}},
    dependencies=[Depends(solo_parametros_conocidos)],
)
async def listar(
    servicio: ServicioDep,
    _usuario: PuedeLeer,
    response: Response,
    estado: EstadoTexto | None = None,
    sku: Annotated[str | None, Query(min_length=3, max_length=20)] = None,
    limite: Annotated[int, Query(ge=1, le=PAGINA_MAXIMA)] = 20,
    desplazamiento: Annotated[int, Query(ge=0)] = 0,
) -> list[AutorizacionRespuesta]:
    """Listado filtrado y paginado; el total sin paginar va en ``X-Total-Count``."""
    filas, total = await servicio.listar(
        EstadoAutorizacion(estado) if estado else None, sku, limite, desplazamiento
    )
    response.headers["X-Total-Count"] = str(total)
    return [a_respuesta(a) for a in filas]


@router.get(
    "/{autorizacion_id}",
    response_model=AutorizacionRespuesta,
    responses={**ERRORES_SEGURIDAD, 404: {}},
)
async def obtener(
    autorizacion_id: str, servicio: ServicioDep, _usuario: PuedeLeer
) -> AutorizacionRespuesta:
    return a_respuesta(await servicio.obtener(autorizacion_id))


@router.get(
    "/{autorizacion_id}/eventos",
    response_model=list[EventoRespuesta],
    responses={**ERRORES_SEGURIDAD, 404: {}},
)
async def eventos(
    autorizacion_id: str, servicio: ServicioDep, _usuario: PuedeLeer
) -> list[EventoRespuesta]:
    """Historial de auditoría: cada cambio de estado con su fecha y su autor (sub)."""
    return [
        EventoRespuesta(estado=e.estado.value, fecha=e.fecha, sub=e.sub)
        for e in await servicio.eventos(autorizacion_id)
    ]


@router.put(
    "/{autorizacion_id}/anulacion",
    response_model=AutorizacionRespuesta,
    responses={**ERRORES_SEGURIDAD, 404: {}},
)
async def anular(
    autorizacion_id: str, servicio: ServicioDep, usuario: PuedeAnular
) -> AutorizacionRespuesta:
    """Idempotente: anular una autorización ya anulada devuelve 200 con el mismo estado."""
    return a_respuesta(await servicio.anular(autorizacion_id, sub=usuario.sujeto))  # anulada_por


@router.delete(
    "/{autorizacion_id}",
    status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
    responses={405: {"description": "Los pagos no se borran: se anulan (cabecera Allow)"}},
)
async def borrar(autorizacion_id: str) -> JSONResponse:
    """Decisión de diseño: un pago nunca se borra; la auditoría exige conservarlo.

    Se responde 405 con la cabecera ``Allow`` indicando los métodos válidos del recurso.
    """
    return JSONResponse(
        status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
        content={
            "detail": "Los pagos no se borran: use "
            f"PUT /api/v1/autorizaciones/{autorizacion_id}/anulacion"
        },
        headers={"Allow": "GET"},
    )
