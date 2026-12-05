"""Rutas del CRUD de escenarios: solo traducen HTTP <-> servicio. Sin lógica de negocio."""

from typing import Annotated

# Query valida los parámetros de la URL; Response deja poner cabeceras; run_in_threadpool saca el
# trabajo bloqueante (la base) del bucle de eventos para que el mamparo limite hilos reales
from fastapi import APIRouter, Path, Query, Response
from fastapi.concurrency import run_in_threadpool

from app.dependencias import EscenariosDep, Escritura, Lectura, MamparoDep
from app.esquemas import (
    RESPUESTA_404,
    RESPUESTA_409,
    RESPUESTA_422,
    RESPUESTA_503,
    RESPUESTAS_SEGURIDAD,
    EscenarioActualizar,
    EscenarioEntrada,
    EscenarioSalida,
)

# El id es SERIAL (INTEGER de 32 bits) en PostgreSQL: un id más grande no puede existir y, sin
# este tope, la base lanzaba "integer out of range" (500). Con el tope FastAPI responde 422.
IdEscenario = Annotated[int, Path(ge=1, le=2_147_483_647)]

# Parcial 3: `responses` documenta en el openapi.json TODO lo que cada ruta puede responder
# (Schemathesis falla si la API devuelve un código que el contrato no menciona)
router = APIRouter(
    prefix="/api/v1/escenarios",
    tags=["escenarios"],
    responses={**RESPUESTAS_SEGURIDAD, **RESPUESTA_422, **RESPUESTA_503},
)


@router.get("", response_model=list[EscenarioSalida])
async def listar(
    _usuario: Lectura,
    servicio: EscenariosDep,
    response: Response,
    limite: Annotated[int, Query(ge=1)] = 20,
    # le: un desplazamiento gigante no cabe en el BIGINT de PostgreSQL (era un 500 en vez de un 422)
    desplazamiento: Annotated[int, Query(ge=0, le=1_000_000_000)] = 0,
) -> list[dict]:
    escenarios, total = await run_in_threadpool(servicio.listar, limite, desplazamiento)
    # El total real (no solo la página) va en una cabecera para que el cliente pagine
    response.headers["X-Total-Count"] = str(total)
    return escenarios


@router.get("/{escenario_id}", response_model=EscenarioSalida, responses=RESPUESTA_404)
async def uno(escenario_id: IdEscenario, _usuario: Lectura, servicio: EscenariosDep) -> dict:
    return await run_in_threadpool(servicio.obtener, escenario_id)


@router.post("", response_model=EscenarioSalida, status_code=201, responses=RESPUESTA_409)
async def crear(
    datos: EscenarioEntrada,
    usuario: Escritura,
    servicio: EscenariosDep,
    mamparo: MamparoDep,
    response: Response,
) -> dict:
    # El mamparo limita las escrituras simultáneas: si está lleno, 503 + Retry-After
    async with mamparo:
        creado = await run_in_threadpool(servicio.crear, datos, usuario.sujeto)
    response.headers["Location"] = f"/api/v1/escenarios/{creado['id']}"
    return creado


@router.put("/{escenario_id}", response_model=EscenarioSalida, responses={**RESPUESTA_404, **RESPUESTA_409})
async def reemplazar(
    escenario_id: IdEscenario,
    datos: EscenarioEntrada,
    usuario: Escritura,
    servicio: EscenariosDep,
    mamparo: MamparoDep,
) -> dict:
    async with mamparo:
        return await run_in_threadpool(servicio.reemplazar, escenario_id, datos, usuario.sujeto)


@router.patch("/{escenario_id}", response_model=EscenarioSalida, responses={**RESPUESTA_404, **RESPUESTA_409})
async def actualizar(
    escenario_id: IdEscenario,
    cambios: EscenarioActualizar,
    usuario: Escritura,
    servicio: EscenariosDep,
    mamparo: MamparoDep,
) -> dict:
    async with mamparo:
        return await run_in_threadpool(servicio.actualizar, escenario_id, cambios, usuario.sujeto)


@router.delete("/{escenario_id}", status_code=204, responses=RESPUESTA_404)
async def eliminar(escenario_id: IdEscenario, usuario: Escritura, servicio: EscenariosDep) -> Response:
    await run_in_threadpool(servicio.eliminar, escenario_id, usuario.sujeto)
    # 204 = "hecho, y no hay cuerpo que devolver"
    return Response(status_code=204)
