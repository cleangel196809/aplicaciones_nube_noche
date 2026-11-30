from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import get_configuracion
from app.errores import ConflictoEstadoPedido, DependenciaNoDisponible, ErrorNegocioDependencia, PedidoNoEncontrado
from app.orquestador import OrquestadorPedidos
from app.pedidos import router as pedidos_router
from app.repositorio import RepositorioPedidosSQL, crear_motor
from app.salud import router as salud_router


def crear_app(orquestador: OrquestadorPedidos | None = None) -> FastAPI:
    cfg = get_configuracion()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0, connect=2.0)) as cliente:
            if not hasattr(app.state, "orquestador"):
                repo = RepositorioPedidosSQL(crear_motor(cfg.url_bd))
                app.state.orquestador = orquestador or OrquestadorPedidos(
                    repo,
                    cliente,
                    url_catalogo=cfg.url_catalogo,
                    url_inventario=cfg.url_inventario,
                    url_pagos=cfg.url_pagos,
                    reintentos_max=cfg.reintentos_max,
                )
            yield

    app = FastAPI(
        title="MercadoAndino - ms-pedidos",
        version="2.0.0",
        docs_url="/docs" if cfg.docs_habilitada else None,
        lifespan=lifespan,
    )

    @app.exception_handler(PedidoNoEncontrado)
    async def _404(_r: Request, exc: PedidoNoEncontrado):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(ConflictoEstadoPedido)
    async def _409(_r: Request, exc: ConflictoEstadoPedido):
        return JSONResponse({"detail": exc.detalle}, status_code=409)

    @app.exception_handler(DependenciaNoDisponible)
    async def _503(_r: Request, exc: DependenciaNoDisponible):
        return JSONResponse(
            {"detail": str(exc)},
            status_code=503,
            headers={"Retry-After": str(exc.reintentar_en)},
        )

    @app.exception_handler(ErrorNegocioDependencia)
    async def _externo(_r: Request, exc: ErrorNegocioDependencia):
        return JSONResponse({"detail": exc.detalle}, status_code=exc.status_code)

    app.include_router(salud_router)
    app.include_router(pedidos_router)
    return app


app = crear_app()
