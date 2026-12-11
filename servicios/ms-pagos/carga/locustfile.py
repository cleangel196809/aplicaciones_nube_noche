"""Carga del recorrido crítico de ms-pagos (Proyecto final · F5).

Recorrido: autorizar un pago (POST con Idempotency-Key) y consultarlo (GET).
El token se pide al emisor de pruebas del clúster (en producción: Keycloak).

    locust -f locustfile.py --headless -u 50 -r 10 -t 3m --host http://ms-pagos \
           --csv resultado --only-summary

Locust cuenta como fallo cualquier respuesta que no sea la esperada; al final se
leen p50, p95 y p99 de resultado_stats.csv y se comparan con el SLO (p95 < 300 ms).
"""

import os
import uuid

import httpx
from locust import HttpUser, between, task

EMISOR = os.environ.get("EMISOR_TOKENS", "http://emisor-pruebas")


def pedir_token() -> str:
    r = httpx.post(
        f"{EMISOR}/token",
        params={"ambitos": "pagos:autorizar pagos:leer", "sub": "locust"},
        timeout=5,
    )
    r.raise_for_status()
    return r.json()["access_token"]


class Comprador(HttpUser):
    wait_time = between(0.1, 0.5)

    def on_start(self) -> None:
        self.client.headers["Authorization"] = f"Bearer {pedir_token()}"

    @task(3)
    def autorizar_y_consultar(self) -> None:
        cabeceras = {"Idempotency-Key": str(uuid.uuid4())}
        cuerpo = {"sku": "CAF-001", "unidades": 1, "medio_pago": "tarjeta"}
        with self.client.post(
            "/api/v1/autorizaciones",
            json=cuerpo,
            headers=cabeceras,
            name="POST /api/v1/autorizaciones",
            catch_response=True,
        ) as r:
            if r.status_code != 201:
                r.failure(f"esperaba 201, llegó {r.status_code}")
                return
            pago_id = r.json()["autorizacion_id"]
        self.client.get(f"/api/v1/autorizaciones/{pago_id}", name="GET /api/v1/autorizaciones/{id}")

    @task(1)
    def listar(self) -> None:
        self.client.get("/api/v1/autorizaciones?limite=10", name="GET /api/v1/autorizaciones")
