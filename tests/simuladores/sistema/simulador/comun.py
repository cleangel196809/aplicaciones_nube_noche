"""Piezas que comparten todos los simuladores.

Un simulador NO es el servicio del compañero: cumple su contrato público (rutas, códigos, cuerpos,
ámbitos, puerto y sondas) para que el sistema completo corra en kind mientras llega el real.
Por eso todo lo que se repite (configuración, tokens, salud, errores, registros y trazas) vive aquí
y cada simulador solo escribe sus rutas.
"""

import asyncio
import json
import logging
import math
import os
import sys
import threading
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Protocol
from urllib.parse import quote

import httpx
import jwt
from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor, SpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_ON, Decision, ParentBased, Sampler, SamplingResult
from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Presupuesto de timeouts del grupo (CONVENCIONES §8): nadie espera sin límite a otro servicio
TIMEOUT_DEPENDENCIAS = httpx.Timeout(connect=2.0, read=3.0, write=2.0, pool=1.0)
# Conexiones reutilizables hacia los otros servicios. keepalive_expiry (30 s) es MENOR que el
# keep-alive del servidor (65 s, ver __main__.py): así siempre cierra primero el cliente. Con los dos en
# 5 s (los valores por defecto) la carga de Locust encontró la carrera: el servidor cerraba justo cuando
# el cliente reusaba la conexión y salía un 503 «X no disponible» falso.
LIMITES_CONEXION = httpx.Limits(max_connections=200, max_keepalive_connections=100, keepalive_expiry=30.0)

log = logging.getLogger("simulador")


# ---------- Configuración (CONVENCIONES §5) ----------


class ConfiguracionComun(BaseSettings):
    """Campos que todo servicio tiene. Cada simulador hereda y pone su prefijo (CATALOGO_, PEDIDOS_...)."""

    model_config = SettingsConfigDict(extra="ignore")

    entorno: Literal["local", "dev", "test", "prod"] = "local"
    nivel_log: str = "INFO"
    docs_habilitada: bool = True
    # Un simulador sin las semillas del contrato (CAF-001...) no sirve para integrar: vienen encendidas
    cargar_datos_ejemplo: bool = True
    seguridad_activa: bool = True
    jwks_url: str = "http://keycloak:8090/realms/mercadoandino/protocol/openid-connect/certs"
    emisor: str = "http://keycloak:8090/realms/mercadoandino"
    audiencia: str = "mercadoandino-api"
    # Vacío = no se exportan trazas (pruebas). En kind apunta al Collector: http://otel-collector:4317
    otlp_endpoint: str = ""
    # Trazas nuevas por segundo y por réplica (0 = todas). Ver MuestreoPorSegundo.
    trazas_por_segundo: float = Field(default=0.0, ge=0, le=1000)

    @field_validator("nivel_log")
    @classmethod
    def _nivel_valido(cls, valor: str) -> str:
        valor = valor.upper()
        if valor not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            raise ValueError("nivel_log debe ser DEBUG, INFO, WARNING o ERROR")
        return valor

    @model_validator(mode="after")
    def _seguridad_en_serio(self) -> "ConfiguracionComun":
        # Apagar la seguridad solo se permite en local/test: en dev o prod ni siquiera arranca
        if not self.seguridad_activa and self.entorno in {"dev", "prod"}:
            raise ValueError("seguridad_activa=false solo se permite en local o test")
        return self


# ---------- Errores (CONVENCIONES §6: siempre con la clave detail) ----------


class ErrorHttp(Exception):
    """Error con su código y su cuerpo JSON. `extra` agrega campos (sku, disponible, estado...)."""

    def __init__(
        self,
        estado: int,
        detail: str,
        extra: dict[str, Any] | None = None,
        cabeceras: dict[str, str] | None = None,
    ) -> None:
        super().__init__(detail)
        self.estado = estado
        self.cuerpo: dict[str, Any] = {"detail": detail, **(extra or {})}
        self.cabeceras = cabeceras or {}


class Error(BaseModel):
    """Forma de todo error en el OpenAPI. Admite campos extra (sku, solicitado, estado, circuito...)."""

    detail: str


_DESCRIPCIONES = {
    400: "El cuerpo no se pudo leer",
    401: "Falta el token o no es válido (cabecera WWW-Authenticate)",
    402: "Pago rechazado",
    403: "El token no trae el ámbito que pide la ruta",
    404: "No existe",
    409: "Choca con el estado actual (repetido o stock insuficiente)",
    502: "Una dependencia respondió mal",
    503: "Una dependencia (o el emisor de tokens) no está disponible",
    504: "Una dependencia no respondió a tiempo",
}


def errores(*codigos: int) -> dict[int | str, dict[str, Any]]:
    """Documenta en el OpenAPI los errores que puede devolver una ruta (Schemathesis los revisa)."""
    return {codigo: {"model": Error, "description": _DESCRIPCIONES[codigo]} for codigo in codigos}


# Errores que puede dar cualquier ruta protegida
ERRORES_SEGURIDAD = errores(401, 403, 503)


# ---------- Seguridad: tokens de Keycloak (RS256) ----------


@dataclass(frozen=True, slots=True)
class Usuario:
    """Identidad ya verificada. `token` se guarda solo para reenviarlo (BFF → pedidos); nunca se registra."""

    sujeto: str
    cliente: str
    ambitos: frozenset[str]
    token: str = ""


class ClienteJwks(Protocol):
    """Lo único que se usa de PyJWKClient: así las pruebas pasan uno local sin red."""

    def get_signing_key_from_jwt(self, token: str) -> Any: ...


_ANONIMO = Usuario("anonimo", "local", frozenset({"*"}))


class Seguridad:
    def __init__(self, config: ConfiguracionComun, jwks: ClienteJwks | None = None) -> None:
        self._config = config
        # lifespan=300: las claves públicas se guardan 5 min. Si Keycloak se cae, los tokens ya
        # emitidos se siguen validando con la clave en caché (no es punto único de falla).
        # cache_keys=True guarda también la clave ya convertida: sin él, cada petición volvía a armar
        # la llave RSA desde el JWKS (CPU por nada en cada token verificado).
        self._jwks = jwks or jwt.PyJWKClient(config.jwks_url, cache_keys=True, lifespan=300, timeout=2)

    def verificar(self, token: str) -> Usuario:
        try:
            clave = self._jwks.get_signing_key_from_jwt(token).key
            datos = jwt.decode(
                token,
                clave,
                algorithms=["RS256"],  # lo fijamos nosotros: el "alg" del token no se consulta
                audience=self._config.audiencia,
                issuer=self._config.emisor,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWKClientConnectionError as exc:
            # Sin caché y sin Keycloak no hay con qué validar: es una dependencia caída, no un token malo
            raise ErrorHttp(503, "keycloak no disponible") from exc
        except jwt.PyJWTError as exc:
            # Solo el TIPO de error: nunca se devuelve ni se registra el token
            raise ErrorHttp(
                401,
                f"Token invalido: {type(exc).__name__}",
                cabeceras={"WWW-Authenticate": 'Bearer error="invalid_token"'},
            ) from exc
        return Usuario(datos["sub"], datos.get("azp", ""), frozenset(datos.get("scope", "").split()), token)

    def autorizar(self, credenciales: HTTPAuthorizationCredentials | None, ambito: str | None) -> Usuario:
        if not self._config.seguridad_activa:
            return _ANONIMO
        if credenciales is None:
            raise ErrorHttp(
                401,
                "Falta la cabecera Authorization: Bearer",
                cabeceras={"WWW-Authenticate": 'Bearer realm="mercadoandino"'},
            )
        usuario = self.verificar(credenciales.credentials)
        if ambito is not None and ambito not in usuario.ambitos:
            # 403 = sé quién eres, pero tu token no alcanza (distinto del 401 = no sé quién eres)
            raise ErrorHttp(
                403,
                f"Se requiere el ambito {ambito}",
                cabeceras={"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{ambito}"'},
            )
        return usuario


# auto_error=False: si falta la cabecera respondemos nosotros 401 (FastAPI solo daría 403)
_bearer = HTTPBearer(auto_error=False)


def requiere(ambito: str) -> Any:
    """Dependencia para las rutas: `usuario: Annotated[Usuario, requiere("pedidos:crear")]`.

    Es una función normal (no async): FastAPI la corre en un hilo aparte, así que la descarga del
    JWKS (que es bloqueante) no congela el bucle de eventos.
    """

    def dependencia(
        request: Request,
        credenciales: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> Usuario:
        seguridad: Seguridad = request.app.state.seguridad
        return seguridad.autorizar(credenciales, ambito)

    return Depends(dependencia)


class TokenDeServicio:
    """Token propio del servicio (client_credentials), con SUS ámbitos y no los del usuario.

    Ejemplo: ana.cliente puede crear pedidos, pero no reservar inventario directamente. Cuando
    ms-pedidos reserva, lo hace con su propio token. Se reutiliza hasta 30 s antes de vencer.
    """

    def __init__(
        self,
        url_token: str,
        cliente_id: str,
        cliente_secreto: str,
        reloj: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url = url_token
        self._id = cliente_id
        self._secreto = cliente_secreto
        self._reloj = reloj
        self._token: str | None = None
        self._vence = 0.0
        self._candado = asyncio.Lock()

    def _vigente(self) -> str | None:
        if self._token is not None and self._reloj() < self._vence - 30:
            return self._token
        return None

    async def obtener(self, http: httpx.AsyncClient) -> str:
        vigente = self._vigente()
        if vigente is not None:
            return vigente
        async with self._candado:  # si 50 peticiones llegan juntas, solo UNA pide token
            vigente = self._vigente()
            if vigente is not None:
                return vigente  # otra petición lo renovó mientras esperábamos
            try:
                respuesta = await http.post(
                    self._url,
                    data={"grant_type": "client_credentials", "client_id": self._id, "client_secret": self._secreto},
                )
            except httpx.TransportError as exc:
                raise ErrorHttp(503, "keycloak no disponible") from exc
            if respuesta.status_code != 200:
                raise ErrorHttp(502, "keycloak respondio mal")
            datos = respuesta.json()
            nuevo = str(datos["access_token"])
            self._token = nuevo
            self._vence = self._reloj() + float(datos.get("expires_in", 60))
            return nuevo


# ---------- Cortacircuitos hacia una dependencia ----------

CERRADO, ABIERTO, MEDIO_ABIERTO = "closed", "open", "half-open"


class CircuitoAbierto(Exception):
    def __init__(self, reintentar_en: int) -> None:
        super().__init__(f"circuito abierto, reintentar en {reintentar_en} s")
        self.reintentar_en = reintentar_en


class Circuito:
    """Mismo diseño que el de ms-confiabilidad (ADR-0016), pero para asyncio: un solo hilo, sin candado.

    Cerrado: todo pasa y se cuentan los fallos SEGUIDOS. Al llegar a `fallos_max` se abre.
    Abierto: se falla al instante durante `reset_segundos` (503 en milisegundos, sin esperar timeouts).
    Medio abierto: pasa UNA llamada de prueba; si sale bien se cierra, si falla se vuelve a abrir.
    """

    def __init__(self, fallos_max: int, reset_segundos: float, reloj: Callable[[], float] = time.monotonic) -> None:
        self._fallos_max = fallos_max
        self._reset = reset_segundos
        self._reloj = reloj
        self._fallos = 0
        self._abierto_desde: float | None = None
        self._prueba_en_curso = False

    @property
    def estado(self) -> str:
        if self._abierto_desde is None:
            return CERRADO
        if self._reloj() - self._abierto_desde >= self._reset:
            return MEDIO_ABIERTO
        return ABIERTO

    def pedir_paso(self) -> None:
        estado = self.estado
        if estado == CERRADO:
            return
        if estado == MEDIO_ABIERTO and not self._prueba_en_curso:
            self._prueba_en_curso = True
            return
        falta = self._reset - (self._reloj() - (self._abierto_desde or 0.0))
        raise CircuitoAbierto(max(1, math.ceil(falta)))

    def exito(self) -> None:
        self._fallos = 0
        self._abierto_desde = None
        self._prueba_en_curso = False

    def fallo(self) -> None:
        self._prueba_en_curso = False
        if self._abierto_desde is not None:
            self._abierto_desde = self._reloj()  # falló la prueba: otro periodo completo abierto
            return
        self._fallos += 1
        if self._fallos >= self._fallos_max:
            self._abierto_desde = self._reloj()


# ---------- Llamadas a otros servicios ----------


@dataclass
class Dependencia:
    """Un servicio del que dependemos: su nombre (para los errores), su URL base y su circuito."""

    nombre: str
    url: str
    circuito: Circuito | None = None


async def llamar(
    http: httpx.AsyncClient,
    dependencia: Dependencia,
    metodo: str,
    ruta: str,
    *,
    token: str = "",
    cabeceras: dict[str, str] | None = None,
    aceptar_5xx: frozenset[int] = frozenset(),
    **kwargs: Any,
) -> httpx.Response:
    """Llama a una dependencia y traduce sus fallas según CONVENCIONES §6.

    Conexión rechazada o sin DNS → 503; no respondió a tiempo → 504; respondió 5xx → 502.
    Los 4xx (404, 409, 402) son del negocio: se devuelven tal cual para que el llamador decida.
    """
    circuito = dependencia.circuito
    if circuito is not None:
        try:
            circuito.pedir_paso()
        except CircuitoAbierto as exc:
            raise ErrorHttp(
                503,
                f"{dependencia.nombre} no disponible",
                extra={"circuito": "abierto"},
                cabeceras={"Retry-After": str(exc.reintentar_en)},
            ) from exc
    todas = dict(cabeceras or {})
    if token:
        todas["Authorization"] = f"Bearer {token}"
    try:
        respuesta = await http.request(metodo, f"{dependencia.url}{ruta}", headers=todas, **kwargs)
    except (httpx.ReadTimeout, httpx.WriteTimeout) as exc:
        _anotar_fallo(circuito)
        raise ErrorHttp(504, f"{dependencia.nombre} no respondio") from exc
    except httpx.TransportError as exc:  # ConnectError, ConnectTimeout, sin DNS, conexión cortada...
        _anotar_fallo(circuito)
        raise ErrorHttp(503, f"{dependencia.nombre} no disponible", cabeceras={"Retry-After": "1"}) from exc
    if respuesta.status_code >= 500 and respuesta.status_code not in aceptar_5xx:
        _anotar_fallo(circuito)
        raise ErrorHttp(502, f"{dependencia.nombre} respondio mal")
    if circuito is not None:
        circuito.exito()
    return respuesta


def segmento(valor: str) -> str:
    """Escapa un valor que va dentro de una ruta (un sku con "/" o "?" no puede cambiar la URL destino)."""
    return quote(valor, safe="")


def _anotar_fallo(circuito: Circuito | None) -> None:
    if circuito is not None:
        circuito.fallo()


# ---------- Registros JSON y trazas ----------


def registrar(evento: str, **campos: Any) -> None:
    """Una línea JSON por evento en la salida estándar (factor XI: el entorno las recoge)."""
    log.info(json.dumps({"evento": evento, **campos}, ensure_ascii=False, default=str))


class MuestreoPorSegundo(Sampler):
    """Decide si una traza NUEVA se guarda: hasta `por_segundo` por segundo (cubeta de fichas).

    Parcial 3: con el 100 % de las peticiones trazadas, la carga de Locust subía el p95 de 34 ms a
    380 ms (exportar los tramos le quitaba la CPU al BFF). Muestrear un porcentaje fijo tampoco sirve:
    con poco tráfico una compra suelta podía quedar sin trazar. Con un límite por segundo, cuando hay
    poco tráfico se traza TODO y con carga el costo de observar queda acotado. Va dentro de
    ParentBased: si la petición ya viene con un traceparent muestreado, se respeta esa decisión.
    """

    def __init__(self, por_segundo: float, reloj: Callable[[], float] = time.monotonic) -> None:
        self._por_segundo = por_segundo
        self._capacidad = max(1.0, por_segundo)  # al menos una ficha: con 0,5/s se traza una cada 2 s
        self._fichas = self._capacidad
        self._reloj = reloj
        self._ultimo = reloj()
        self._candado = threading.Lock()  # el muestreador se llama desde varios hilos

    def should_sample(self, parent_context: Any, trace_id: int, name: str, *args: Any, **kwargs: Any) -> SamplingResult:
        with self._candado:
            ahora = self._reloj()
            self._fichas = min(self._capacidad, self._fichas + (ahora - self._ultimo) * self._por_segundo)
            self._ultimo = ahora
            if self._fichas < 1:
                return SamplingResult(Decision.DROP)
            self._fichas -= 1
        return SamplingResult(Decision.RECORD_AND_SAMPLE)

    def get_description(self) -> str:
        return f"MuestreoPorSegundo{{{self._por_segundo}}}"


def configurar_trazas(
    app: FastAPI,
    http: httpx.AsyncClient,
    servicio: str,
    endpoint: str,
    exportador: SpanExporter | None = None,
    trazas_por_segundo: float = 0.0,
) -> TracerProvider | None:
    """Trazas OpenTelemetry: cada simulador manda sus tramos al Collector y propaga `traceparent`.

    Así una compra deja UNA traza con bff-web, ms-pedidos, ms-catalogo, ms-inventario y ms-pagos.
    `exportador` lo usan las pruebas (en memoria); en el clúster se exporta por OTLP gRPC.
    """
    if not endpoint and exportador is None:
        return None
    raiz = MuestreoPorSegundo(trazas_por_segundo) if trazas_por_segundo > 0 else ALWAYS_ON
    proveedor = TracerProvider(
        resource=Resource.create({"service.name": servicio, "service.namespace": "mercadoandino"}),
        sampler=ParentBased(root=raiz),
    )
    if exportador is not None:
        proveedor.add_span_processor(SimpleSpanProcessor(exportador))
    else:
        proveedor.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, insecure=True)))
    # Las sondas no se trazan: serían miles de tramos sin valor. Tampoco los tramos internos de
    # "receive"/"send" de ASGI: eran 3 tramos extra por petición que no explican nada en Tempo.
    FastAPIInstrumentor.instrument_app(
        app, tracer_provider=proveedor, excluded_urls="health", exclude_spans=["receive", "send"]
    )
    HTTPXClientInstrumentor.instrument_client(http, tracer_provider=proveedor)
    return proveedor


class RegistroDePeticiones:
    """Middleware ASGI puro: una línea JSON por petición con método, ruta, estado y duración.

    Parcial 3: antes era @app.middleware("http") (BaseHTTPMiddleware), que envuelve cada respuesta en
    flujos de anyio. Con 200 usuarios de Locust ese costo de CPU se notaba en el p95; este solo mira
    pasar el código de estado. Las sondas (/health...) no se registran: serían ruido cada 5 s.
    """

    def __init__(self, app: ASGIApp, servicio: str) -> None:
        self.app = app
        self.servicio = servicio

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"].startswith("/health"):
            await self.app(scope, receive, send)
            return
        inicio = time.perf_counter()
        estado = 500  # si la app revienta antes de responder, el registro dice 500

        async def enviar(mensaje: Message) -> None:
            nonlocal estado
            if mensaje["type"] == "http.response.start":
                estado = mensaje["status"]
            await send(mensaje)

        try:
            await self.app(scope, receive, enviar)
        finally:
            registrar(
                "peticion",
                servicio=self.servicio,
                metodo=scope["method"],
                ruta=scope["path"],
                estado=estado,
                duracion_ms=round((time.perf_counter() - inicio) * 1000, 1),
            )


# ---------- La aplicación base de todo simulador ----------


class Salud(BaseModel):
    estado: str
    servicio: str | None = None


def crear_base(
    servicio: str,
    titulo: str,
    config: ConfiguracionComun,
    *,
    jwks: ClienteJwks | None = None,
    transporte: httpx.AsyncBaseTransport | None = None,
    exportador: SpanExporter | None = None,
    diagnostico_extra: Callable[[], dict[str, Any]] | None = None,
) -> FastAPI:
    """Arma la app con lo común: cliente HTTP, seguridad, errores, registros, trazas y sondas.

    `transporte` permite que en las pruebas las llamadas viajen en memoria a otro simulador.
    """
    # UN cliente HTTP por proceso (nunca uno por petición): reutiliza conexiones. Se cierra al apagar.
    http = httpx.AsyncClient(timeout=TIMEOUT_DEPENDENCIAS, limits=LIMITES_CONEXION, transport=transporte)
    proveedor: TracerProvider | None = None

    @asynccontextmanager
    async def ciclo_de_vida(_app: FastAPI) -> AsyncIterator[None]:
        registrar("arranque", servicio=servicio, entorno=config.entorno)
        try:
            yield
        finally:
            await http.aclose()
            if proveedor is not None:
                proveedor.shutdown()  # manda los últimos tramos antes de morir
            registrar("apagado", servicio=servicio)

    app = FastAPI(
        title=f"MercadoAndino - {titulo} (simulador)",
        version="1.0.0",
        docs_url="/docs" if config.docs_habilitada else None,
        redoc_url=None,
        lifespan=ciclo_de_vida,
    )
    app.state.config = config
    app.state.http = http
    app.state.seguridad = Seguridad(config, jwks)
    logging.basicConfig(level=config.nivel_log, format="%(message)s", stream=sys.stdout, force=True)
    logging.getLogger("httpx").setLevel(logging.WARNING)  # cada llamada ya queda en nuestro registro JSON
    proveedor = configurar_trazas(app, http, servicio, config.otlp_endpoint, exportador, config.trazas_por_segundo)
    instancia = os.environ.get("HOSTNAME", servicio)  # en Kubernetes es el nombre del pod
    app.state.instancia = instancia

    @app.exception_handler(ErrorHttp)
    async def _error_http(_request: Request, exc: ErrorHttp) -> JSONResponse:
        return JSONResponse(exc.cuerpo, status_code=exc.estado, headers=exc.cabeceras)

    app.add_middleware(RegistroDePeticiones, servicio=servicio)

    @app.get("/health", response_model=Salud, tags=["salud"])
    def salud() -> Salud:
        return Salud(estado="activo", servicio=servicio)

    # Liveness: solo dice "el proceso responde". Nunca mira dependencias (si no, una caída ajena
    # reiniciaría este pod sin motivo).
    @app.get("/health/live", response_model=Salud, response_model_exclude_none=True, tags=["salud"])
    def vivo() -> Salud:
        return Salud(estado="vivo")

    # Readiness: el simulador no tiene base de datos; estar listo = la app terminó de arrancar.
    # Tampoco mira dependencias: si pedidos dejara de estar listo cuando cae inventario, no podría
    # responder el 503 rápido que pide la verificación 10 (y la falla se volvería cascada).
    @app.get("/health/ready", response_model=Salud, response_model_exclude_none=True, tags=["salud"])
    def listo() -> Salud:
        return Salud(estado="listo")

    @app.get("/diagnostico", tags=["salud"])
    def diagnostico() -> dict[str, Any]:
        datos: dict[str, Any] = {
            "entorno": config.entorno,
            "nivel_log": config.nivel_log,
            "servicio": servicio,
            "instancia": instancia,
            "simulador": True,
        }
        if diagnostico_extra is not None:
            datos.update(diagnostico_extra())
        return datos

    # FastAPI responde 400 cuando el cuerpo ni siquiera se puede leer (bytes que no son JSON), pero no
    # lo pone en el openapi.json. Schemathesis lo encontró (ST103): se documenta en toda ruta con cuerpo.
    generar_openapi = app.openapi

    def openapi_con_400() -> dict[str, Any]:
        if app.openapi_schema is None:
            for operaciones in generar_openapi().get("paths", {}).values():
                for operacion in operaciones.values():
                    if "requestBody" in operacion:
                        operacion["responses"].setdefault("400", {"description": _DESCRIPCIONES[400]})
        return app.openapi_schema or {}

    app.openapi = openapi_con_400  # type: ignore[method-assign]
    return app
