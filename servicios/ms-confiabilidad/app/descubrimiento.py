"""Registro en Consul (semana 4): el servicio se anuncia con la comprobación de READINESS."""

import asyncio

import httpx
import structlog

from app.config import Configuracion

log = structlog.get_logger()

NOMBRE = "ms-confiabilidad"


def construir_registro(config: Configuracion) -> dict:
    """Arma el JSON que Consul espera. El id es único por réplica: nombre-host-puerto."""
    id_instancia = f"{NOMBRE}-{config.host_anunciado}-{config.puerto_servicio}"
    return {
        "ID": id_instancia,
        "Name": NOMBRE,
        "Address": config.host_anunciado,
        "Port": config.puerto_servicio,
        "Tags": ["peso=1"],  # etiqueta que lee el balanceador ponderado de A09
        "Check": {
            "CheckID": f"{id_instancia}-ready",
            "Name": "readiness (la base responde)",
            # Se registra la de READINESS, no la de vida: si la base cae, Consul saca la réplica del pool
            "HTTP": f"http://{config.host_anunciado}:{config.puerto_servicio}/health/ready",
            "Interval": "5s",
            "Timeout": "2s",
            # Si queda en rojo más de un minuto, Consul la borra solo (no quedan fantasmas)
            "DeregisterCriticalServiceAfter": "1m",
        },
    }


async def registrar(config: Configuracion, cliente: httpx.AsyncClient, intentos: int = 5, pausa: float = 2.0) -> bool:
    """Registra la réplica; Consul puede tardar en arrancar, por eso se reintenta unas veces."""
    for numero in range(1, intentos + 1):
        try:
            r = await cliente.put(f"{config.consul_url}/v1/agent/service/register", json=construir_registro(config))
            r.raise_for_status()
            log.info("consul_registrado", servicio=NOMBRE, intento=numero)
            return True
        except httpx.HTTPError as exc:
            log.warning("consul_no_disponible", intento=numero, error=type(exc).__name__)
            await asyncio.sleep(pausa)
    return False


async def desregistrar(config: Configuracion, cliente: httpx.AsyncClient) -> None:
    """Al apagarse, la réplica se da de baja para que nadie le mande tráfico."""
    id_instancia = construir_registro(config)["ID"]
    try:
        await cliente.put(f"{config.consul_url}/v1/agent/service/deregister/{id_instancia}")
        log.info("consul_desregistrado", servicio=NOMBRE)
    except httpx.HTTPError as exc:
        log.warning("consul_desregistro_fallido", error=type(exc).__name__)
