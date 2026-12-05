"""Punto de entrada del contenedor: `python -m simulador` arranca el que diga SIM_SERVICIO.

Una sola imagen base para los seis simuladores; el Dockerfile fija SIM_SERVICIO y SIM_PUERTO con
el argumento de construcción SERVICIO, así cada imagen (mercadoandino/ms-catalogo:1.0.0...) es fija.
"""

import os

import uvicorn

# Dentro del contenedor hay que escuchar en todas las interfaces (si no, el Service no llega al
# pod); quien aísla es la red del pod y la NetworkPolicy, no la dirección de escucha.
TODAS_LAS_INTERFACES = "0.0.0.0"  # nosec B104

SERVICIOS = {
    "ms-catalogo": ("simulador.catalogo", 8001),
    "ms-inventario": ("simulador.inventario", 8002),
    "ms-pedidos": ("simulador.pedidos", 8003),
    "ms-pagos": ("simulador.pagos", 8004),
    "bff-web": ("simulador.bff", 8080),
    "keycloak": ("simulador.emisor", 8090),
}


def elegir(servicio: str) -> tuple[str, int]:
    """Módulo y puerto del simulador; un nombre desconocido detiene el arranque con un mensaje claro."""
    if servicio not in SERVICIOS:
        raise SystemExit(f"SIM_SERVICIO desconocido: {servicio!r}. Opciones: {', '.join(SERVICIOS)}")
    return SERVICIOS[servicio]


def main() -> None:
    modulo, puerto = elegir(os.environ.get("SIM_SERVICIO", ""))
    uvicorn.run(
        f"{modulo}:crear_app",
        factory=True,  # uvicorn llama a crear_app() y la configuración se lee del entorno
        host=os.environ.get("SIM_HOST", TODAS_LAS_INTERFACES),
        port=int(os.environ.get("SIM_PUERTO", str(puerto))),
        access_log=False,  # cada simulador ya registra sus peticiones en JSON
        log_level="warning",
        # Con SIGTERM termina lo que está atendiendo (máximo 20 s) y sale. El pod da 30 s.
        timeout_graceful_shutdown=20,
        # Keep-alive MÁS LARGO que el de quien llama (Traefik cierra a los 30 s, httpx a los 30 s):
        # así nunca cierra el servidor una conexión que el cliente está a punto de reusar. Con el valor
        # por defecto (5 s) la carga dio 502 de Traefik y 503 falsos entre servicios.
        timeout_keep_alive=65,
    )


if __name__ == "__main__":
    main()
