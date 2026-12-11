"""Rutas de salud y diagnóstico. Solo traducen HTTP."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.dependencias import ConfigDep
from app.esquemas import DiagnosticoSalida, SaludSalida

NOMBRE_SERVICIO = "ms-pagos"

router = APIRouter(tags=["salud"])


@router.get("/health", response_model=SaludSalida)
async def salud() -> SaludSalida:
    return SaludSalida(estado="activo", servicio=NOMBRE_SERVICIO)


@router.get("/health/live", response_model=SaludSalida)
async def vida() -> SaludSalida:
    """Vida: el proceso responde. Solo le sirve al orquestador para reiniciarlo."""
    return SaludSalida(estado="activo", servicio=NOMBRE_SERVICIO)


@router.get("/health/ready", response_model=SaludSalida, responses={503: {}})
async def lista(request: Request):
    """Preparación: toca la base. Si no responde, el servicio NO está listo (503)
    y Consul deja de enviarle tráfico."""
    try:
        await request.app.state.repositorio.verificar()
    except Exception:
        return JSONResponse(
            status_code=503, content={"estado": "no_lista", "servicio": NOMBRE_SERVICIO}
        )
    return SaludSalida(estado="lista", servicio=NOMBRE_SERVICIO)


@router.get("/diagnostico", response_model=DiagnosticoSalida)
async def diagnostico(config: ConfigDep) -> DiagnosticoSalida:
    return DiagnosticoSalida(entorno=config.entorno, nivel_log=config.nivel_log)
