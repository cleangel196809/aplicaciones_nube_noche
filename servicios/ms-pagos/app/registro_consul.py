"""Registro de ms-pagos en Consul (semana 4, ampliado en el Parcial 2).

- Se registra al arrancar y se cancela en el ``finally`` del lifespan.
- La comprobación de salud que mira Consul es **readiness** (``/health/ready``,
  que toca la base): si la base cae, Consul deja de enviar tráfico a esta réplica.
  La de vida (``/health/live``) solo le sirve al orquestador para reiniciarla.
- El nombre, la dirección anunciada y el puerto salen de variables de entorno
  (``NOMBRE_SERVICIO``, ``HOST_ANUNCIADO``, ``PUERTO_SERVICIO``), nunca del código.
- Si Consul no responde, el servicio arranca igual y lo deja en el registro de
  logs: un registro fallido no debe tumbar los pagos.
"""

import httpx
import structlog

from app.config import Configuracion

log = structlog.get_logger()


def id_instancia(config: Configuracion) -> str:
    """Único por réplica: ``nombre-host-puerto``."""
    return f"{config.nombre_servicio}-{config.host_anunciado}-{config.puerto}"


def carga_registro(config: Configuracion) -> dict:
    return {
        "ID": id_instancia(config),
        "Name": config.nombre_servicio,
        "Address": config.host_anunciado,
        "Port": config.puerto,
        "Tags": [f"peso={config.peso_servicio}", "version=2.0.0"],
        "Check": {
            "Name": "readiness",
            "HTTP": f"http://{config.host_anunciado}:{config.puerto}/health/ready",
            "Interval": "10s",
            "Timeout": "2s",
            "DeregisterCriticalServiceAfter": "1m",
        },
    }


async def registrar(http: httpx.AsyncClient, config: Configuracion) -> bool:
    if not config.consul_url:
        return False
    try:
        r = await http.put(
            f"{config.consul_url}/v1/agent/service/register", json=carga_registro(config)
        )
        r.raise_for_status()
        log.info("consul_registrado", id=id_instancia(config))
        return True
    except httpx.HTTPError as exc:
        log.warning("consul_no_registrado", error=type(exc).__name__)
        return False


async def cancelar(http: httpx.AsyncClient, config: Configuracion) -> None:
    if not config.consul_url:
        return
    try:
        await http.put(
            f"{config.consul_url}/v1/agent/service/deregister/{id_instancia(config)}"
        )
        log.info("consul_cancelado", id=id_instancia(config))
    except httpx.HTTPError as exc:
        log.warning("consul_no_cancelado", error=type(exc).__name__)
