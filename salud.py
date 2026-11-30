from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter(tags=["salud"])


@router.get("/health/live")
async def live():
    return {"estado": "vivo"}


@router.get("/health/ready")
async def ready(request: Request):
    try:
        request.app.state.orquestador.listar(None, 1, 0)
    except Exception:
        return JSONResponse({"estado": "no_lista"}, status_code=503)
    return {"estado": "lista"}
