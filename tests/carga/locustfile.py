"""Carga sobre los recorridos críticos de MercadoAndino, entrando por el perímetro (Traefik) como un cliente real.

    make carga        # 200 usuarios, 3 minutos; informe en reportes/ (carga.html y carga_stats.csv)

Dos tipos de usuario, en proporción 4 a 1:
- Comprador (ana.cliente): mira el catálogo, abre fichas y compra. La compra es el recorrido que genera
  ingresos: BFF -> pedidos -> (catálogo y reserva en paralelo) -> pago. Pasa por cinco servicios.
- Operador (olga.operadora): usa ms-confiabilidad (A06): calcula disponibilidades y guarda escenarios
  en su PostgreSQL. Es el recorrido crítico de A06.

Los tokens llegan por variables de entorno (scripts/token.sh los pide a Keycloak): este archivo no tiene
claves. Un token dura 5 minutos, que alcanza para la carga de 3 minutos del enunciado.
"""

import os
import random
import uuid

from locust import HttpUser, between, task

SKUS = ("CAF-001", "PAN-001", "CHO-001", "QUE-001", "ARE-001")
MEDIOS_DE_PAGO = ("tarjeta", "pse", "efectivo")
# Cadena del sistema para la serie: cada servicio con la disponibilidad que prometió en su SLO
CADENA = [
    {"nombre": "bff-web", "disponibilidad": 0.999},
    {"nombre": "ms-pedidos", "disponibilidad": 0.995},
    {"nombre": "ms-inventario", "disponibilidad": 0.999},
    {"nombre": "ms-pagos", "disponibilidad": 0.999},
]


def _token(variable: str) -> str:
    valor = os.environ.get(variable, "")
    if not valor:
        # Falla de una vez y con un mensaje claro, no con 200 usuarios recibiendo 401
        raise SystemExit(f"Falta {variable}: pídalo con  {variable}=$(bash scripts/token.sh ...)")
    return valor


def _cuerpo(respuesta) -> dict:  # noqa: ANN001 (respuesta de Locust)
    try:
        datos = respuesta.json()
    except ValueError:
        return {}
    return datos if isinstance(datos, dict) else {}


class Comprador(HttpUser):
    weight = 4
    wait_time = between(1, 3)  # un usuario piensa entre clic y clic

    def on_start(self) -> None:
        self.client.headers["Authorization"] = f"Bearer {_token('TOKEN_CLIENTE')}"

    @task(3)
    def ver_catalogo(self) -> None:
        self.client.get("/bff/v1/catalogo", name="GET /bff/v1/catalogo")

    @task(3)
    def ver_ficha(self) -> None:
        self.client.get(f"/bff/v1/fichas/{random.choice(SKUS)}", name="GET /bff/v1/fichas/{sku}")

    @task(2)
    def comprar(self) -> None:
        compra = {"sku": random.choice(SKUS), "unidades": 1, "medio_pago": random.choice(MEDIOS_DE_PAGO)}
        # Idempotency-Key nueva por compra: si el cliente reintenta, no se cobra dos veces
        with self.client.post(
            "/bff/v1/compras",
            json=compra,
            headers={"Idempotency-Key": str(uuid.uuid4())},
            name="POST /bff/v1/compras",
            catch_response=True,
        ) as respuesta:
            # Un 201 que no dice CONFIRMADO también es una falla del recorrido
            if respuesta.status_code == 201 and _cuerpo(respuesta).get("estado") == "CONFIRMADO":
                respuesta.success()
            else:
                respuesta.failure(f"{respuesta.status_code}: {respuesta.text[:120]}")


class Operador(HttpUser):
    weight = 1
    wait_time = between(1, 3)

    def on_start(self) -> None:
        self.client.headers["Authorization"] = f"Bearer {_token('TOKEN_OPERADOR')}"

    @task(3)
    def calcular_serie(self) -> None:
        self.client.post(
            "/api/v1/disponibilidad/serie", json={"servicios": CADENA}, name="POST /api/v1/disponibilidad/serie"
        )

    @task(1)
    def guardar_y_leer_escenario(self) -> None:
        escenario = {
            "nombre": f"carga-{uuid.uuid4().hex[:16]}",  # el nombre es único en la base: 409 si se repite
            "slo": 0.995,
            "servicios": [{**servicio, "replicas": 3} for servicio in CADENA],
        }
        with self.client.post(
            "/api/v1/escenarios", json=escenario, name="POST /api/v1/escenarios", catch_response=True
        ) as respuesta:
            if respuesta.status_code != 201:
                respuesta.failure(f"{respuesta.status_code}: {respuesta.text[:120]}")
                return
            respuesta.success()
        # Leer lo recién guardado prueba que las réplicas comparten la base (no guardan estado propio)
        self.client.get(f"/api/v1/escenarios/{_cuerpo(respuesta)['id']}", name="GET /api/v1/escenarios/{id}")
