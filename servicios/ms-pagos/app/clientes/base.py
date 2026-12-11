"""Llamada GET común a las dependencias: resiliencia + traducción de fallos.

Aquí se decide qué significa cada fallo para el negocio:

| Lo que pasa                                        | Excepción de dominio            | HTTP |
|----------------------------------------------------|---------------------------------|------|
| Circuito abierto (fallos seguidos)                 | ``DependenciaNoDisponible``     | 503 en < 1 s + Retry-After |
| Conexión rechazada / sin DNS (tras los reintentos) | ``DependenciaNoDisponible``     | 503  |
| Conectó pero no respondió a tiempo / presupuesto   | ``DependenciaSinRespuesta``     | 504  |
| Respondió 5xx o algo inesperado                    | ``DependenciaRespondioMal``     | 502  |
| Rechazó el token reenviado (401/403)               | ``AccesoDenegadoPorDependencia``| 403  |
| Respondió 404                                      | ``None`` (decide el llamador)   | —    |
"""

from dataclasses import dataclass
from typing import Any

import httpx
import pybreaker

from app.errores import AccesoDenegadoPorDependencia, DependenciaRespondioMal
from app.resiliencia import consultar_con_resiliencia


@dataclass(frozen=True)
class Dependencia:
    """Todo lo necesario para llamar a un servicio vecino de forma resiliente."""

    nombre: str  # "ms-catalogo" | "ms-inventario": aparece en los mensajes de error
    http: httpx.AsyncClient  # el único cliente creado en el lifespan
    url_base: str
    breaker: pybreaker.CircuitBreaker  # uno por dependencia, compartido entre peticiones
    intentos: int
    presupuesto_segundos: float


async def obtener_json(
    dep: Dependencia, ruta: str, autorizacion: str | None = None
) -> dict[str, Any] | None:
    """GET a ``url_base + ruta``. Devuelve el JSON, ``None`` si es 404, o lanza un error de dominio.

    ``autorizacion`` es la cabecera ``Authorization`` del usuario, que se reenvía tal cual
    (propagación de identidad: el vecino decide con los permisos del usuario, no con los nuestros).
    """
    cabeceras = {"Authorization": autorizacion} if autorizacion else {}

    async def operacion() -> httpx.Response:
        respuesta = await dep.http.get(f"{dep.url_base}{ruta}", headers=cabeceras)
        if respuesta.status_code >= 500:
            respuesta.raise_for_status()  # 5xx: cuenta como fallo del circuito
        return respuesta

    try:
        respuesta = await consultar_con_resiliencia(
            dep.nombre,
            dep.breaker,
            operacion,
            intentos=dep.intentos,
            presupuesto_segundos=dep.presupuesto_segundos,
        )
        if respuesta.status_code == 404:
            return None
        if respuesta.status_code in (401, 403):
            raise AccesoDenegadoPorDependencia(dep.nombre)
        respuesta.raise_for_status()
        return respuesta.json()
    except httpx.HTTPStatusError as exc:
        raise DependenciaRespondioMal(dep.nombre) from exc
    except ValueError as exc:  # cuerpo que no es JSON
        raise DependenciaRespondioMal(dep.nombre) from exc
