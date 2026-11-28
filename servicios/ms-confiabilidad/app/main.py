"""Ensambla la aplicación: configuración, repositorio, observabilidad, errores y rutas.

Aquí solo se CONECTAN piezas; la lógica vive en servicios/ y en dominio/.
"""
import asyncio
from contextlib import asynccontextmanager

import httpx

# Fábrica de la app: se llama con configuración propia en las pruebas y sin argumentos en producción
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

# generate_latest produce el texto que Prometheus sabe leer en /metrics
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app import metricas
from app.config import Configuracion, get_configuracion
from app.descubrimiento import desregistrar, registrar
from app.errores import (
    EscenarioDuplicado,
    EscenarioNoEncontrado,
    SistemaSaturado,
    ValorFueraDeRango,
)
from app.observabilidad import configurar_registros, configurar_trazas, instalar_correlacion
from app.repositorios import crear_repositorio
from app.repositorios.base import RepositorioEscenarios
from app.resiliencia import Mamparo
from app.rutas import confiabilidad, escenarios, salud
from app.servicios.escenarios import ServicioEscenarios

VERSION = "2.0.0"
NOMBRE_SERVICIO = "ms-confiabilidad"


def crear_app(
    config: Configuracion | None = None,
    repositorio: RepositorioEscenarios | None = None,
    exportador=None,
) -> FastAPI:
    """Construye la aplicación.

    - `config`: configuración explícita (pruebas). Si no viene, se lee del entorno (falla temprano).
    - `repositorio`: repositorio explícito (pruebas). Si no viene, la fábrica elige memoria o SQL.
    - `exportador`: exportador de trazas en memoria (pruebas). Si no viene, se usa OTLP hacia el Collector.
    """
    cfg = config or get_configuracion()
    configurar_registros(cfg.nivel_log)
    metricas.configurar_metricas()

    # Trazas: en pruebas (entorno=test) no se exporta nada, salvo que se inyecte un exportador
    proveedor = None
    if exportador is not None or cfg.entorno != "test":
        proveedor = configurar_trazas(NOMBRE_SERVICIO, VERSION, cfg.entorno, cfg.otlp_endpoint, exportador)

    repo = repositorio or crear_repositorio(cfg)
    tracer = proveedor.get_tracer("mercadoandino.confiabilidad") if proveedor else None
    servicio = ServicioEscenarios(repo, cfg, tracer)

    @asynccontextmanager
    async def ciclo_de_vida(_app: FastAPI):
        # Al arrancar: el medidor refleja lo que ya hay guardado (la base sobrevive a los reinicios)
        metricas.escenarios_guardados.add(repo.contar())
        tarea = None
        cliente = httpx.AsyncClient(timeout=2.0)
        if cfg.consul_url:
            # En segundo plano: si Consul tarda en arrancar, la API no se queda esperando
            tarea = asyncio.create_task(registrar(cfg, cliente))
        yield
        # Al apagar: se da de baja en Consul para que nadie le mande tráfico
        if tarea is not None:
            tarea.cancel()
            await desregistrar(cfg, cliente)
        await cliente.aclose()

    app = FastAPI(
        title="MercadoAndino - Confiabilidad",
        version=VERSION,
        docs_url="/docs" if cfg.docs_habilitada else None,
        redoc_url=None,
        lifespan=ciclo_de_vida,
    )
    # Estas piezas son UNA por aplicación; las rutas las reciben por inyección de dependencias
    app.state.escenarios = servicio
    app.state.mamparo = Mamparo(cfg.mamparo_max_concurrentes)
    # El proveedor de trazas se guarda para poder forzar el envío pendiente (pruebas y apagado limpio)
    app.state.proveedor_trazas = proveedor
    # Las rutas piden la configuración con Depends(get_configuracion): aquí se les da la de esta app
    app.dependency_overrides[get_configuracion] = lambda: cfg

    instalar_correlacion(app, NOMBRE_SERVICIO)
    if proveedor is not None:
        # Crea el tramo de cada petición y LEE la cabecera traceparent: así la traza cruza servicios
        FastAPIInstrumentor.instrument_app(
            app, tracer_provider=proveedor, excluded_urls="health,metrics"
        )

    # ---------- Traducción de errores de dominio a HTTP (un solo lugar) ----------

    @app.exception_handler(ValorFueraDeRango)
    async def manejar_fuera_de_rango(request: Request, exc: ValorFueraDeRango) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"detail": str(exc), "campo": exc.campo, "valor": exc.valor, "regla": exc.regla},
        )

    @app.exception_handler(EscenarioNoEncontrado)
    async def manejar_no_encontrado(request: Request, exc: EscenarioNoEncontrado) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(EscenarioDuplicado)
    async def manejar_duplicado(request: Request, exc: EscenarioDuplicado) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(SistemaSaturado)
    async def manejar_saturado(request: Request, exc: SistemaSaturado) -> JSONResponse:
        # Retry-After le dice al cliente cuántos segundos esperar antes de reintentar
        return JSONResponse(
            status_code=503, content={"detail": str(exc)}, headers={"Retry-After": str(exc.reintentar_en)}
        )

    # ---------- Rutas ----------

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        # Texto en formato Prometheus con los tres instrumentos propios (y los del proceso)
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    app.include_router(salud.router)
    app.include_router(confiabilidad.router)
    app.include_router(escenarios.router)
    return app


def __getattr__(nombre: str):
    """Permite `uvicorn app.main:app` SIN crear la app al importar el módulo.

    Si `app` se creara al importar, cada prueba que haga `from app.main import crear_app`
    abriría la base de datos real y leería el entorno de mi PC. Así la app se arma solo
    cuando uvicorn (o quien sea) la pide por su nombre.
    """
    if nombre == "app":
        globals()["app"] = crear_app()  # se guarda: la siguiente vez ya existe y no se vuelve a crear
        return globals()["app"]
    raise AttributeError(nombre)
