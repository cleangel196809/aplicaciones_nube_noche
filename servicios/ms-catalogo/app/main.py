from contextlib import asynccontextmanager

import httpx
import structlog
from fastapi import FastAPI, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_configuracion
from app.dependencias import Eliminacion, Escritura
from app.errores import (
    FiltroInvalido,
    ProductoDuplicado,
    ProductoNoEncontrado,
    ProductoYaActivo,
    SistemaSaturado,
)
from app.esquemas import (
    ErrorDeConsulta,
    ProductoActualizar,
    ProductoCrear,
    ProductoReemplazar,
    ProductoRespuesta,
)
from app.observabilidad import (
    configurar_registros,
    configurar_trazas,
    instalar_correlacion,
)
from app.repositorios.sql import crear_repositorio
from app.resiliencia import Mamparo
from app.servicios.catalogo import ServicioCatalogo

log = structlog.get_logger()

RESPUESTAS_ESCRITURA: dict[int | str, dict[str, str]] = {
    401: {"description": "Token ausente o inválido"},
    403: {"description": "Ámbito insuficiente"},
    404: {"description": "Producto no encontrado"},
    503: {"description": "Mamparo saturado"},
}


def crear_app(servicio: ServicioCatalogo | None = None) -> FastAPI:
    cfg = get_configuracion()
    configurar_registros(cfg.nivel_log)
    proveedor = None
    if cfg.entorno in {"dev", "prod"}:
        proveedor = configurar_trazas(
            cfg.servicio, "3.0.0", cfg.entorno, cfg.otlp_endpoint
        )

    svc = servicio or ServicioCatalogo(crear_repositorio(cfg), cfg.pagina_tamano_maximo)
    mamparo = Mamparo(cfg.mamparo_max_concurrentes)
    service_id = f"{cfg.servicio}-{cfg.puerto}"

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if cfg.consul_url:
            registro = {
                "ID": service_id,
                "Name": cfg.servicio,
                "Address": cfg.host_anunciado,
                "Port": cfg.puerto,
                "Check": {
                    "HTTP": f"http://{cfg.host_anunciado}:{cfg.puerto}/health/ready",
                    "Interval": "10s",
                    "Timeout": "3s",
                },
            }
            try:
                async with httpx.AsyncClient(timeout=3.0) as cliente:
                    respuesta = await cliente.put(
                        f"{cfg.consul_url}/v1/agent/service/register", json=registro
                    )
                    respuesta.raise_for_status()
            except (httpx.HTTPError, httpx.InvalidURL) as exc:
                log.warning("consul_registro_fallo", error=str(exc))
        try:
            yield
        finally:
            if cfg.consul_url:
                try:
                    async with httpx.AsyncClient(timeout=3.0) as cliente:
                        respuesta = await cliente.put(
                            f"{cfg.consul_url}/v1/agent/service/deregister/{service_id}"
                        )
                        respuesta.raise_for_status()
                except (httpx.HTTPError, httpx.InvalidURL) as exc:
                    log.warning("consul_baja_fallo", error=str(exc))

    app = FastAPI(
        title="MercadoAndino - ms-catalogo",
        version="3.0.0",
        docs_url="/docs" if cfg.docs_habilitada else None,
        lifespan=lifespan,
    )
    instalar_correlacion(app, cfg.servicio, cfg.replica)
    if proveedor is not None:
        FastAPIInstrumentor.instrument_app(
            app,
            tracer_provider=proveedor,
            excluded_urls="/health(/live|/ready)?$,/metrics$",
        )

    @app.exception_handler(ProductoNoEncontrado)
    async def _404(_r: Request, exc: ProductoNoEncontrado):
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(ProductoDuplicado)
    async def _409_dup(_r: Request, exc: ProductoDuplicado):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(ProductoYaActivo)
    async def _409_act(_r: Request, exc: ProductoYaActivo):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(FiltroInvalido)
    async def _422(_r: Request, exc: FiltroInvalido):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(SistemaSaturado)
    async def _503(_r: Request, exc: SistemaSaturado):
        return JSONResponse(
            {"detail": str(exc)},
            status_code=503,
            headers={"Retry-After": str(exc.reintentar_en)},
        )

    @app.get("/health")
    @app.get("/health/live")
    async def live():
        return {"estado": "vivo", "servicio": cfg.servicio}

    @app.get(
        "/health/ready", responses={503: {"description": "Base de datos no disponible"}}
    )
    def ready():
        try:
            svc.ping()
        except (SQLAlchemyError, OSError):
            return JSONResponse(
                {"detail": "Base de datos no disponible"}, status_code=503
            )
        return {"estado": "listo", "servicio": cfg.servicio}

    @app.get("/diagnostico")
    async def diagnostico():
        return {
            "servicio": cfg.servicio,
            "puerto": cfg.puerto,
            "entorno": cfg.entorno,
            "tipo_repositorio": cfg.tipo_repositorio,
            "pagina_tamano_maximo": cfg.pagina_tamano_maximo,
            "mamparo_max_concurrentes": cfg.mamparo_max_concurrentes,
        }

    @app.get("/metrics", include_in_schema=False)
    async def metrics():
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get(
        "/api/v1/productos",
        response_model=list[ProductoRespuesta],
        responses={
            422: {
                "model": ErrorDeConsulta,
                "description": "Parámetros o rango inválidos",
            }
        },
    )
    def listar(
        response: Response,
        categoria: str | None = None,
        q: str | None = None,
        precio_min: float | None = Query(default=None, ge=0),
        precio_max: float | None = Query(default=None, ge=0),
        incluir_inactivos: bool = False,
        limite: int = Query(
            default=min(20, cfg.pagina_tamano_maximo), ge=1, le=cfg.pagina_tamano_maximo
        ),
        desplazamiento: int = Query(default=0, ge=0, le=2_147_483_647),
    ):
        filas, total = svc.listar(
            categoria,
            q,
            precio_min,
            precio_max,
            incluir_inactivos,
            limite,
            desplazamiento,
        )
        response.headers["X-Total-Count"] = str(total)
        return filas

    @app.get(
        "/api/v1/productos/{sku}",
        response_model=ProductoRespuesta,
        responses={404: {"description": "Producto no encontrado"}},
    )
    def obtener(sku: str):
        return svc.obtener(sku)

    @app.post(
        "/api/v1/productos",
        response_model=ProductoRespuesta,
        status_code=201,
        responses={
            401: {"description": "Token ausente o inválido"},
            403: {"description": "Ámbito insuficiente"},
            409: {"description": "SKU duplicado"},
            503: {"description": "Mamparo saturado"},
        },
    )
    async def crear(datos: ProductoCrear, response: Response, usuario: Escritura):
        async with mamparo:
            producto = await run_in_threadpool(svc.crear, datos)
        log.info("producto_creado", sku=producto.sku, sub=usuario.sujeto)
        response.headers["Location"] = f"/api/v1/productos/{producto.sku}"
        return producto

    @app.put(
        "/api/v1/productos/{sku}",
        response_model=ProductoRespuesta,
        responses=RESPUESTAS_ESCRITURA,
    )
    async def reemplazar(sku: str, datos: ProductoReemplazar, usuario: Escritura):
        async with mamparo:
            producto = await run_in_threadpool(svc.reemplazar, sku, datos)
        log.info("producto_reemplazado", sku=sku, sub=usuario.sujeto)
        return producto

    @app.patch(
        "/api/v1/productos/{sku}",
        response_model=ProductoRespuesta,
        responses=RESPUESTAS_ESCRITURA,
    )
    async def actualizar(sku: str, datos: ProductoActualizar, usuario: Escritura):
        async with mamparo:
            producto = await run_in_threadpool(svc.actualizar, sku, datos)
        log.info("producto_actualizado", sku=sku, sub=usuario.sujeto)
        return producto

    @app.delete(
        "/api/v1/productos/{sku}", status_code=204, responses=RESPUESTAS_ESCRITURA
    )
    async def eliminar(sku: str, usuario: Eliminacion):
        async with mamparo:
            await run_in_threadpool(svc.eliminar, sku)
        log.info("producto_desactivado", sku=sku, sub=usuario.sujeto)
        return Response(status_code=204)

    @app.post(
        "/api/v1/productos/{sku}/restauracion",
        response_model=ProductoRespuesta,
        responses={
            **RESPUESTAS_ESCRITURA,
            409: {"description": "El SKU ya está activo"},
        },
    )
    async def restaurar(sku: str, usuario: Eliminacion):
        async with mamparo:
            producto = await run_in_threadpool(svc.restaurar, sku)
        log.info("producto_restaurado", sku=sku, sub=usuario.sujeto)
        return producto

    return app


app = crear_app()
