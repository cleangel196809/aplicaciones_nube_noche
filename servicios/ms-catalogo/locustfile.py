import os

from locust import FastHttpUser, between, events, task

SLO_P95_MS = float(os.getenv("SLO_P95_MS", "300"))
SLO_DISPONIBILIDAD = float(os.getenv("SLO_DISPONIBILIDAD", "0.995"))
SKU_CARGA = os.getenv("CATALOGO_SKU_CARGA", "CAF-001")


class LecturaCatalogo(FastHttpUser):
    wait_time = between(0.3, 0.8)
    connection_timeout = 3.0
    network_timeout = 5.0

    @task(3)
    def listar(self):
        with self.client.get(
            "/api/v1/productos?categoria=cafe&limite=10",
            name="/api/v1/productos [filtro]",
            catch_response=True,
        ) as respuesta:
            if respuesta.status_code != 200:
                respuesta.failure(f"Se esperaba 200 y llegó {respuesta.status_code}")
                return
            try:
                productos = respuesta.json()
            except ValueError:
                respuesta.failure("El listado no contiene JSON")
                return
            if (
                not isinstance(productos, list)
                or "X-Total-Count" not in respuesta.headers
            ):
                respuesta.failure("El listado incumple el contrato")

    @task
    def consultar(self):
        with self.client.get(
            f"/api/v1/productos/{SKU_CARGA}",
            name="/api/v1/productos/{sku}",
            catch_response=True,
        ) as respuesta:
            if respuesta.status_code != 200:
                respuesta.failure(f"Se esperaba 200 y llegó {respuesta.status_code}")
                return
            try:
                producto = respuesta.json()
            except ValueError:
                respuesta.failure("El producto no contiene JSON")
                return
            if not isinstance(producto, dict) or producto.get("sku") != SKU_CARGA:
                respuesta.failure("El producto devuelto no coincide con el SKU")


@events.quitting.add_listener
def evaluar_slo(environment, **_kwargs):
    estadisticas = environment.stats.total
    solicitudes = estadisticas.num_requests
    if solicitudes == 0:
        print("Locust no registró solicitudes.")
        environment.process_exit_code = 1
        return
    p50 = estadisticas.get_response_time_percentile(0.50)
    p95 = estadisticas.get_response_time_percentile(0.95)
    p99 = estadisticas.get_response_time_percentile(0.99)
    exitos = 1 - estadisticas.fail_ratio
    print(
        f"SLO de la muestra | solicitudes={solicitudes} errores={estadisticas.num_failures} "
        f"p50={p50}ms p95={p95}ms p99={p99}ms exitos={exitos:.2%} | "
        f"umbrales p95<={SLO_P95_MS:g}ms exitos>={SLO_DISPONIBILIDAD:.2%}"
    )
    if p95 > SLO_P95_MS or exitos < SLO_DISPONIBILIDAD:
        environment.process_exit_code = 1
