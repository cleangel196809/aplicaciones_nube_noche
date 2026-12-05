"""El sistema simulado completo EN MEMORIA: seis apps conectadas por una red falsa, sin sockets.

Cada app recibe su propia "tarjeta de red" (Conexion) y todas cuelgan de la misma Red. La Red
manda cada petición a la app del host (http://ms-inventario/... → app de inventario) y deja
romper cosas a propósito: apagar un host, hacerlo lento o que responda un código fijo.

Las contraseñas y secretos de prueba se generan al vuelo (secrets): nada queda escrito.
"""

import secrets
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from opentelemetry.sdk.trace.export import SpanExporter

from simulador import bff, catalogo, emisor, inventario, pagos, pedidos
from simulador.emisor import JwksLocal, LlaveFirma

EMISOR = "http://keycloak:8090/realms/mercadoandino"
AUDIENCIA = "mercadoandino-api"
TODOS_LOS_AMBITOS = (
    "catalogo:escribir catalogo:eliminar inventario:leer inventario:ajustar inventario:reservar "
    "pagos:autorizar pagos:leer pagos:anular pedidos:crear pedidos:leer pedidos:cancelar"
)


class Red(httpx.AsyncBaseTransport):
    """Red en memoria entre los simuladores. Guarda cada llamada para poder revisarla."""

    def __init__(self) -> None:
        self.apps: dict[str, httpx.ASGITransport] = {}
        self.caidos: set[str] = set()  # conexión rechazada (como un Service sin pods)
        self.lentos: set[str] = set()  # no responde a tiempo (timeout de lectura)
        self.cortes: set[tuple[str, str]] = set()  # (host, método) que fallan: p. ej. solo los DELETE
        self.fijas: dict[str, httpx.Response] = {}  # el host responde siempre esto (500, 422...)
        self.llamadas: list[tuple[str, str, str]] = []

    def conectar(self, host: str, app: FastAPI) -> None:
        self.apps[host] = httpx.ASGITransport(app=app)

    def para(self) -> "Conexion":
        return Conexion(self)

    def cuantas(self, host: str, metodo: str | None = None) -> int:
        return sum(1 for h, m, _ in self.llamadas if h == host and metodo in (None, m))

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host
        self.llamadas.append((host, request.method, request.url.path))
        if host in self.caidos or host not in self.apps or (host, request.method) in self.cortes:
            raise httpx.ConnectError("conexion rechazada", request=request)
        if host in self.lentos:
            raise httpx.ReadTimeout("no respondio a tiempo", request=request)
        if host in self.fijas:
            fija = self.fijas[host]
            return httpx.Response(fija.status_code, headers=fija.headers, content=fija.content, request=request)
        return await self.apps[host].handle_async_request(request)


class Conexion(httpx.AsyncBaseTransport):
    """Tarjeta de red de UNA app (las trazas envuelven el transporte de cada cliente por separado)."""

    def __init__(self, red: Red) -> None:
        self._red = red

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._red.handle_async_request(request)


class Reloj:
    """Reloj que solo avanza cuando la prueba lo dice (circuitos sin dormir de verdad)."""

    def __init__(self) -> None:
        self.ahora = 1000.0

    def __call__(self) -> float:
        return self.ahora

    def avanzar(self, segundos: float) -> None:
        self.ahora += segundos


@dataclass
class Sistema:
    red: Red
    llave: LlaveFirma
    claves: dict[str, str]
    reloj: Reloj
    apps: dict[str, FastAPI] = field(default_factory=dict)

    def cliente(self, host: str) -> httpx.AsyncClient:
        """Cliente de prueba que entra por la misma red (como un usuario que llama al servicio)."""
        return httpx.AsyncClient(transport=self.red.para(), base_url=f"http://{host}")

    def token(self, ambitos: str = TODOS_LOS_AMBITOS, **cambios: Any) -> str:
        """Firma un token como lo haría Keycloak; `cambios` permite romperlo (aud, iss, exp...)."""
        ahora = int(time.time())
        carga = {
            "iss": EMISOR,
            "aud": AUDIENCIA,
            "sub": "prueba",
            "azp": "pruebas",
            "scope": ambitos,
            "iat": ahora,
            "exp": ahora + 300,
            **cambios,
        }
        return self.llave.firmar(carga)

    def auth(self, ambitos: str = TODOS_LOS_AMBITOS) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token(ambitos)}"}


def armar_sistema(exportador: SpanExporter | None = None, breaker_fallos: int = 3) -> Sistema:
    red = Red()
    llave = LlaveFirma()
    claves = {nombre: secrets.token_urlsafe(16) for nombre in ("ana", "pablo", "olga", "pedidos", "pagos", "bff")}
    reloj = Reloj()
    sistema = Sistema(red, llave, claves, reloj)
    comunes: dict[str, Any] = {"entorno": "test", "emisor": EMISOR, "audiencia": AUDIENCIA}

    def opciones() -> dict[str, Any]:
        return {"jwks": JwksLocal(llave), "transporte": red.para(), "exportador": exportador}

    sistema.apps = {
        "keycloak": emisor.crear_app(
            emisor.Configuracion(
                **comunes,
                clave_ana_cliente=claves["ana"],
                clave_pablo_sinambito=claves["pablo"],
                clave_olga_operadora=claves["olga"],
                secreto_ms_pedidos=claves["pedidos"],
                secreto_ms_pagos=claves["pagos"],
                secreto_bff_web=claves["bff"],
            ),
            llave=llave,
            **opciones(),
        ),
        "ms-catalogo": catalogo.crear_app(catalogo.Configuracion(**comunes), **opciones()),
        "ms-inventario": inventario.crear_app(inventario.Configuracion(**comunes), **opciones()),
        "ms-pagos": pagos.crear_app(pagos.Configuracion(**comunes, cliente_secreto=claves["pagos"]), **opciones()),
        "ms-pedidos": pedidos.crear_app(
            pedidos.Configuracion(
                **comunes, cliente_secreto=claves["pedidos"], breaker_fallos=breaker_fallos, breaker_reset_segundos=10
            ),
            reloj=reloj,
            **opciones(),
        ),
        "bff-web": bff.crear_app(
            bff.Configuracion(**comunes, cliente_secreto=claves["bff"], breaker_fallos=breaker_fallos),
            reloj=reloj,
            **opciones(),
        ),
    }
    for host, app in sistema.apps.items():
        red.conectar(host, app)
    return sistema


@pytest.fixture
def sistema() -> Sistema:
    return armar_sistema()


@pytest.fixture
async def api(sistema: Sistema) -> AsyncIterator[dict[str, httpx.AsyncClient]]:
    """Un cliente por servicio, ya con token de todos los ámbitos (cada prueba lo quita si quiere 401)."""
    clientes = {host: sistema.cliente(host) for host in sistema.apps}
    for cliente in clientes.values():
        cliente.headers.update(sistema.auth())
    yield clientes
    for cliente in clientes.values():
        await cliente.aclose()
