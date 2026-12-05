"""Rutas de salud y diagnóstico (públicas: las consultan Consul y el orquestador, no un usuario)."""

import structlog
from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool

# JSONResponse para poder devolver un 503 con cuerpo propio cuando la base no responde
from fastapi.responses import JSONResponse

# Importa la dependencia personalizada que inyecta la configuración
from app.dependencias import ConfigDep
from app.esquemas import SaludSalida, respuesta_documentada

log = structlog.get_logger()

# Instancia el enrutador asociando las rutas a la categoría "salud"
router = APIRouter(tags=["salud"])


@router.get("/health")
def health() -> dict:
    # Contrato del Parcial 1 (CONVENCIONES.md §4): se conserva igual para no romper a nadie
    return {"estado": "activo", "servicio": "ms-confiabilidad"}


@router.get("/health/live")
def live() -> dict:
    # Liveness: "el proceso está vivo". No toca la base a propósito: si la base cae no hay que matar el proceso
    return {"estado": "activo"}


@router.get(
    "/health/ready",
    response_model=SaludSalida,
    responses={503: respuesta_documentada(SaludSalida, "La base no responde: el pod sale del Service (NotReady)")},
)
async def ready(request: Request):
    # Readiness: "puedo atender peticiones de verdad". Toca la base; si falla, NO está lista.
    # Consul registra ESTA comprobación: una réplica registrada pero rota es peor que una ausente.
    try:
        await run_in_threadpool(request.app.state.escenarios.verificar_base)
    except Exception as exc:  # cualquier fallo de la base significa "no lista"
        log.warning("readiness_fallida", error=type(exc).__name__)
        return JSONResponse({"estado": "no_lista"}, status_code=503)
    return {"estado": "lista"}


@router.get("/diagnostico")
def diagnostico(config: ConfigDep, request: Request) -> dict:
    # Endpoint de inspección: solo valores NO sensibles (jamás url_bd con contraseña ni la URL de claves)
    return {
        "entorno": config.entorno,
        "nivel_log": config.nivel_log,
        "docs_habilitada": config.docs_habilitada,
        "minutos_mes_defecto": config.minutos_mes_defecto,
        "decimales_porcentaje": config.decimales_porcentaje,
        "tipo_repositorio": config.tipo_repositorio,
        "seguridad_activa": config.seguridad_activa,
        "mamparo_max_concurrentes": config.mamparo_max_concurrentes,
        # Parcial 3: closed / open / half-open (con repositorio en memoria no hay circuito)
        "estado_circuito_base": getattr(request.app.state.repositorio, "estado", "sin-circuito"),
    }
