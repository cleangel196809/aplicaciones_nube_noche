"""Ensambla la aplicación: lifespan, middleware, manejadores de errores y routers.

Aquí no hay lógica de negocio.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import structlog
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, generate_latest

from app import registro_consul
from app.config import Configuracion, get_configuracion
from app.errores import (
    AccesoDenegadoPorDependencia,
    AutorizacionNoEncontrada,
    DependenciaNoDisponible,
    DependenciaRespondioMal,
    DependenciaSinRespuesta,
    ErrorDominio,
    LimiteFueraDeRango,
    PagoRechazado,
    ProductoNoEncontrado,
    SistemaSaturado,
    SolicitudEnCurso,
    StockInsuficiente,
)
from app.observabilidad import (
    VERSION_SERVICIO,
    configurar_metricas,
    configurar_registros,
    configurar_trazas,
    instalar_correlacion,
)
from app.repositorios.memoria import AlmacenIdempotenciaMemoria, RepositorioAutorizacionesMemoria
from app.repositorios.sql import (
    AlmacenIdempotenciaSQL,
    RepositorioAutorizacionesSQL,
    crear_motor,
)
from app.resiliencia import Mamparo, crear_breaker
from app.rutas import autorizaciones, salud

VERSION = VERSION_SERVICIO


def crear_cliente_http(config: Configuracion) -> httpx.AsyncClient:
    """Un único cliente con los cuatro relojes y límites explícitos."""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(
            connect=config.timeout_connect,
            read=config.timeout_read,
            write=config.timeout_write,
            pool=config.timeout_pool,
        ),
        limits=httpx.Limits(
            max_connections=config.max_conexiones,
            max_keepalive_connections=config.max_conexiones_keepalive,
        ),
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    config = get_configuracion()
    configurar_registros(config.nivel_log)
    log = structlog.get_logger()
    app.state.http = crear_cliente_http(config)
    # Tramos hijos (y propagación de traceparent) en cada llamada a catálogo e inventario.
    HTTPXClientInstrumentor.instrument_client(app.state.http)
    # Un cortocircuito por dependencia, compartido por todas las peticiones del proceso.
    app.state.breakers = {
        nombre: crear_breaker(nombre, config.breaker_fallos, config.breaker_reset_segundos)
        for nombre in ("ms-catalogo", "ms-inventario")
    }
    app.state.mamparo = Mamparo(config.mamparo_max_concurrentes)
    app.state.motor = None
    if config.tipo_repositorio == "sql":
        app.state.motor = crear_motor(config.url_bd)
        app.state.repositorio = RepositorioAutorizacionesSQL(app.state.motor)
        app.state.idempotencia = AlmacenIdempotenciaSQL(app.state.motor)
    else:
        app.state.repositorio = RepositorioAutorizacionesMemoria()
        app.state.idempotencia = AlmacenIdempotenciaMemoria()
    log.info(
        "arranque",
        servicio="ms-pagos",
        entorno=config.entorno,
        repositorio=config.tipo_repositorio,
        seguridad_activa=config.seguridad_activa,
        trazas_exportadas=bool(config.otlp_endpoint),
    )
    await registro_consul.registrar(app.state.http, config)
    try:
        yield
    finally:
        await registro_consul.cancelar(app.state.http, config)
        await app.state.http.aclose()
        if app.state.motor is not None:
            app.state.motor.dispose()
        log.info("apagado", servicio="ms-pagos")


def crear_app() -> FastAPI:
    config = get_configuracion()
    configurar_trazas(config.entorno, config.otlp_endpoint)
    configurar_metricas(config.entorno)
    app = FastAPI(
        title="MercadoAndino - Pagos",
        version=VERSION,
        lifespan=lifespan,
        docs_url="/docs" if config.docs_habilitada else None,
        redoc_url="/redoc" if config.docs_habilitada else None,
    )

    instalar_correlacion(app)  # X-Request-Id y registro JSON de cada petición

    # Traducción de excepciones de dominio a HTTP (siempre con la clave "detail").
    codigos: dict[type[ErrorDominio], int] = {
        PagoRechazado: 402,
        AccesoDenegadoPorDependencia: 403,
        SistemaSaturado: 503,
        ProductoNoEncontrado: 404,
        AutorizacionNoEncontrada: 404,
        StockInsuficiente: 409,
        SolicitudEnCurso: 409,
        LimiteFueraDeRango: 422,
        DependenciaRespondioMal: 502,
        DependenciaNoDisponible: 503,
        DependenciaSinRespuesta: 504,
    }

    @app.exception_handler(ErrorDominio)
    async def manejar_error_dominio(_: Request, exc: ErrorDominio) -> JSONResponse:
        codigo = codigos.get(type(exc), 500)
        return JSONResponse(
            status_code=codigo,
            content={"detail": exc.detail, **exc.extra()},
            headers=exc.encabezados(),
        )

    @app.get("/metrics", include_in_schema=False)
    async def metricas_prometheus() -> Response:
        """Métricas en formato Prometheus (las tres de negocio y las de HTTP)."""
        return Response(generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)

    app.include_router(salud.router)
    app.include_router(autorizaciones.router)
    # Se instrumenta al final: el tramo del servidor envuelve también al middleware,
    # así cada línea de registro lleva el trace_id de su petición.
    FastAPIInstrumentor.instrument_app(app, excluded_urls="health,metrics")
    return app


app = crear_app()
