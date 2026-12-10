"""Integración MercadoAndino en un clúster kind dedicado a las pruebas."""

import argparse
import csv
import json
import os
import secrets
import subprocess
import time
from urllib.parse import urlencode

NS = "mercadoandino"
CONTEXT = os.environ.get("E2E_CONTEXT") or os.environ.get("KUBE_CONTEXT") or "kind-andino"
KUBECTL = os.environ.get("E2E_KUBECTL", "kubectl")
DOCKER = os.environ.get("E2E_DOCKER", "docker")
SERVICES = (
    "ms-catalogo",
    "ms-inventario",
    "ms-pagos",
    "ms-pedidos",
    "bff-web",
    "ms-confiabilidad",
)
CATALOGO = "http://ms-catalogo"
PRODUCTOS = "/api/v1/productos"
PERIMETRO = os.environ.get("E2E_PERIMETRO", "http://traefik")
PEDIDOS = os.environ.get("E2E_PEDIDOS", "http://ms-pedidos")
TEMPO = os.environ.get("E2E_TEMPO", "http://tempo:3200")
LOKI = os.environ.get("E2E_LOKI", "http://loki:3100")
LOCUST_CSV = os.environ.get("E2E_LOCUST_CSV", "")

REMOTE_HTTP = """
import json
import math
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

params = json.loads(sys.stdin.readline())

def request():
    start = time.monotonic()
    req = Request(
        params['url'],
        data=params['body'].encode() if params.get('body') is not None else None,
        method=params.get('method', 'GET'),
        headers=params.get('headers', {}),
    )
    try:
        response = urlopen(req, timeout=5)
    except HTTPError as error:
        response = error
    except (URLError, TimeoutError, OSError):
        return {'status': 0, 'headers': {}, 'body': None, 'ms': (time.monotonic() - start) * 1000}
    with response:
        body = response.read(2_000_000).decode('utf-8', 'replace')
        try:
            body = json.loads(body)
        except ValueError:
            pass
        return {
            'status': response.code,
            'headers': {key.lower(): value for key, value in response.headers.items()},
            'body': body,
            'ms': (time.monotonic() - start) * 1000,
        }

duration = params.get('seconds', 0)
if not duration:
    print(json.dumps(request()))
    sys.exit(0)

first = request()
print('TRAFICO_ACTIVO', flush=True)
latencies = [first['ms']]
errors = {str(first['status']): 1} if first['status'] != 200 else {}
end = time.monotonic() + duration
while time.monotonic() < end:
    result = request()
    if result['status'] != 200:
        code = str(result['status'])
        errors[code] = errors.get(code, 0) + 1
    latencies.append(result['ms'])
    time.sleep(0.1)
latencies.sort()
print(json.dumps({
    'peticiones': len(latencies),
    'errores': errors,
    'p95_ms': round(latencies[math.ceil(len(latencies) * .95) - 1], 2),
}))
"""


def command(args, *, stdin=None, timeout=180):
    result = subprocess.run(
        args, input=stdin, text=True, encoding="utf-8", errors="replace",
        capture_output=True, timeout=timeout, check=False,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or "sin salida"
        raise RuntimeError(detail)
    return result.stdout.strip()


def kube(*args, stdin=None):
    return command(
        [KUBECTL, "--context", CONTEXT, "--namespace", NS, "--request-timeout=125s", *args],
        stdin=stdin,
    )


def kget(resource, *args):
    return json.loads(kube("get", resource, *args, "-o", "json"))


def expect(condition, message):
    if not condition:
        raise RuntimeError(message)


def wait_check(condition, message, seconds=60):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = condition()
        if result:
            return result
        time.sleep(1)
    raise RuntimeError(message)


def remote_args():
    return [
        KUBECTL, "--context", CONTEXT, "--namespace", NS, "--request-timeout=180s", "exec", "-i",
        "deployment/cliente-e2e", "--", "python", "-c", REMOTE_HTTP,
    ]


def http(url, method="GET", body=None, *, headers=None, token=None):
    headers = dict(headers or {})
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if isinstance(body, dict):
        headers["Content-Type"] = "application/json"
        body = json.dumps(body)
    request = json.dumps({"url": url, "method": method, "body": body, "headers": headers})
    return json.loads(command(remote_args(), stdin=request + "\n", timeout=35))


def code(response, expected):
    expect(
        response["status"] == expected,
        f"HTTP {response['status']}; se esperaba {expected}",
    )


def snapshot(application="ms-catalogo"):
    pods = kget("pods", "-l", f"app={application}")["items"]
    return {
        pod["metadata"]["uid"]: {
            "name": pod["metadata"]["name"],
            "ip": pod["status"].get("podIP"),
            "ready": any(
                c["type"] == "Ready" and c["status"] == "True"
                for c in pod["status"].get("conditions", [])
            ),
            "restarts": sum(
                c["restartCount"] for c in pod["status"].get("containerStatuses", [])
            ),
        }
        for pod in pods
        if not pod["metadata"].get("deletionTimestamp")
    }


def rollout(deployment):
    kube("rollout", "status", f"deployment/{deployment}", "--timeout=120s")


def nodes():
    items = kget("nodes")["items"]
    expect(
        items and all(
            any(c["type"] == "Ready" and c["status"] == "True" for c in node["status"]["conditions"])
            for node in items
        ),
        "kind no tiene nodos listos",
    )
    kget("namespace", NS)
    version = json.loads(kube("version", "-o", "json"))["serverVersion"]["gitVersion"]
    return f"{CONTEXT}, Kubernetes {version}, {len(items)} nodo(s), namespace {NS}"


def replicas(services):
    deployments = {item["metadata"]["name"]: item for item in kget("deployments")["items"]}
    unready = {
        name: deployments.get(name, {}).get("status", {}).get("readyReplicas", 0)
        for name in services
        if deployments.get(name, {}).get("spec", {}).get("replicas") != 3
        or deployments[name].get("status", {}).get("readyReplicas") != 3
    }
    expect(not unready, f"faltan despliegues 3/3: {unready}")
    return ", ".join(f"{name}=3/3" for name in services)


def images(services):
    measurements = []
    for name in services:
        deploy = kget("deployment", name)
        container = deploy["spec"]["template"]["spec"]["containers"][0]
        image = container["image"]
        uid = kube("exec", f"deployment/{name}", "-c", container["name"], "--", "id", "-u")
        size = int(command([DOCKER, "image", "inspect", "--format", "{{.Size}}", image]))
        expect(uid == "10001" and size < 250_000_000, f"{name}: UID {uid}, tamaño {size} B")
        measurements.append(f"{name}: UID {uid}, {size} B")
    return "; ".join(measurements)


def dns():
    kget("service", "ms-inventario")
    result = kube(
        "exec", "deployment/cliente-e2e", "--", "python", "-c",
        "import socket; print(socket.gethostbyname('ms-inventario'))",
    )
    return f"ms-inventario resuelve a {result}"


def catalog_contract():
    code(http(CATALOGO + "/health/live"), 200)
    code(http(CATALOGO + "/health/ready"), 200)
    response = http(CATALOGO + PRODUCTOS)
    code(response, 200)
    expect(isinstance(response["body"], list), "el listado no es una lista")
    expect("x-total-count" in response["headers"], "falta X-Total-Count")
    without = http(CATALOGO + PRODUCTOS, "POST", {"sku": "E2E", "nombre": "E2E", "categoria": "e2e", "precio": 1})
    code(without, 401)
    expect(without["headers"].get("www-authenticate", "").lower().startswith("bearer"), "falta WWW-Authenticate")
    return f"salud 200, listado 200, total {response['headers']['x-total-count']}, escritura anónima 401"


def token_cliente():
    token = os.environ.get("E2E_TOKEN_CLIENTE")
    if token:
        return token
    password = os.environ.get("PASS_CLIENTE")
    expect(password, "falta E2E_TOKEN_CLIENTE o PASS_CLIENTE para ana.cliente")
    keycloak = os.environ.get("E2E_KEYCLOAK", "http://keycloak:8080")
    realm = os.environ.get("E2E_REALM", "mercadoandino")
    response = http(
        f"{keycloak}/realms/{realm}/protocol/openid-connect/token", "POST",
        urlencode({
            "grant_type": "password", "client_id": "cliente-pruebas",
            "username": "ana.cliente", "password": password, "scope": "openid",
        }),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    code(response, 200)
    body = response["body"]
    token = body.get("access_token") if isinstance(body, dict) else None
    expect(token, "Keycloak no entregó access_token")
    return token


def compra_headers(trace):
    return {
        "Idempotency-Key": f"e2e-{secrets.token_hex(12)}",
        "traceparent": f"00-{trace}-{secrets.token_hex(8)}-01",
    }


def producto_prueba():
    return {"sku": os.environ.get("E2E_SKU", "CAF-001"), "cantidad": 1}


def compra_y_cancelacion(state):
    kget("service", "traefik")
    bearer = token_cliente()
    trace = secrets.token_hex(16)
    response = http(
        PERIMETRO + "/bff/v1/compras", "POST", producto_prueba(),
        headers=compra_headers(trace), token=bearer,
    )
    code(response, 201)
    body = response["body"]
    expect(isinstance(body, dict) and body.get("estado") == "CONFIRMADO", "la compra no quedó CONFIRMADO")
    pedido = body.get("pedido_id")
    expect(pedido, "la compra no informa pedido_id")
    state["trace"] = trace
    response = http(f"{PERIMETRO}/bff/v1/compras/{pedido}/cancelacion", "PUT", token=bearer)
    code(response, 200)
    expect(isinstance(response["body"], dict) and response["body"].get("estado") == "CANCELADO", "la cancelación no quedó CANCELADO")
    return "compra 201 CONFIRMADO y cancelación 200 CANCELADO"


def autenticacion():
    kget("service", "traefik")
    product = {"sku": "E2E", "nombre": "E2E", "categoria": "e2e", "precio": 1}
    without = http(PERIMETRO + PRODUCTOS, "POST", product)
    code(without, 401)
    expect(without["headers"].get("www-authenticate", "").lower().startswith("bearer"), "falta WWW-Authenticate")
    bearer = token_cliente()
    code(http(PERIMETRO + PRODUCTOS, "POST", product, token=bearer), 403)
    return "401 con WWW-Authenticate y 403 con token de cliente"


def load_while(action):
    request = json.dumps({
        "url": CATALOGO + PRODUCTOS,
        "seconds": int(os.environ.get("E2E_CARGA_SEGUNDOS", "30")),
    })
    with subprocess.Popen(
        remote_args(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    ) as load:
        load.stdin.write(request + "\n")
        load.stdin.close()
        load.stdin = None
        try:
            expect(load.stdout.readline().strip() == "TRAFICO_ACTIVO", "no empezó el tráfico")
            action()
            expect(load.poll() is None, "la ventana de carga acabó antes de terminar el cambio")
            stdout, stderr = load.communicate(timeout=150)
        except BaseException:
            load.kill()
            load.communicate()
            raise
    expect(load.returncode == 0, stderr.strip() or "falló la carga")
    summary = json.loads(stdout)
    expect(summary["peticiones"] >= 10, f"muestra insuficiente: {summary}")
    expect(not summary["errores"], f"se observaron respuestas fallidas: {summary}")
    return summary


def update(state):
    image = os.environ.get("E2E_ROLLOUT_IMAGE")
    expect(image, "defina E2E_ROLLOUT_IMAGE con la segunda imagen cargada en kind")
    current = kget("deployment", "ms-catalogo")["spec"]["template"]["spec"]["containers"][0]["image"]
    expect(current != image, "actualización requiere una etiqueta distinta")

    def change():
        kube("set", "image", "deployment/ms-catalogo", f"api={image}")
        state["previous_image"] = current
        rollout("ms-catalogo")

    return json.dumps(load_while(change), ensure_ascii=False)


def undo(state):
    expect("previous_image" in state, "no hubo una actualización verificable")

    def change():
        kube("rollout", "undo", "deployment/ms-catalogo")
        rollout("ms-catalogo")

    result = load_while(change)
    current = kget("deployment", "ms-catalogo")["spec"]["template"]["spec"]["containers"][0]["image"]
    expect(current == state["previous_image"], f"reversión dejó la imagen {current}")
    return json.dumps(result, ensure_ascii=False)


def replace_replica():
    before = snapshot()
    expect(len(before) == 3 and all(item["ready"] for item in before.values()), "el catálogo debe comenzar con 3 pods listos")
    name = next(iter(before.values()))["name"]
    start = time.monotonic()
    recovered = []

    def replace():
        kube("delete", "pod", name, "--wait=false")

        def new_ready():
            after = snapshot()
            return len(after) == 3 and set(after) - set(before) and all(pod["ready"] for pod in after.values())

        wait_check(new_ready, "el catálogo no recuperó 3/3 con un pod nuevo bajo carga", seconds=90)
        recovered.append(round(time.monotonic() - start, 2))

    result = load_while(replace)
    expect(result["p95_ms"] <= 300, f"p95 sobre el SLO: {result}")
    result["reemplazo_s"] = recovered[0]
    result["pod_eliminado"] = name
    return json.dumps(result, ensure_ascii=False)


def scale(deployment, replicas_count):
    kube("scale", f"deployment/{deployment}", f"--replicas={replicas_count}")


def dependency():
    original = kget("deployment", "ms-inventario")["spec"]["replicas"]
    expect(original > 0, "inventario debe comenzar disponible")
    bearer = token_cliente()
    attempts = int(os.environ.get("E2E_INTENTOS_CIRCUITO", "6"))
    expect(attempts > 0, "E2E_INTENTOS_CIRCUITO debe ser positivo")
    try:
        scale("ms-inventario", 0)
        wait_check(lambda: not snapshot("ms-inventario"), "inventario sigue teniendo pods")
        for _ in range(attempts):
            response = http(
                PEDIDOS + "/api/v1/pedidos", "POST", producto_prueba(),
                headers=compra_headers(secrets.token_hex(16)), token=bearer,
            )
            circuit = "circuit" in json.dumps(response["body"]).lower()
            circuit |= bool(response["headers"].get("retry-after"))
            if response["status"] == 503 and response["ms"] < 1000 and circuit:
                return f"HTTP 503 en {response['ms']:.1f} ms con señal de circuito"
        raise RuntimeError(f"circuito no evidenciado: HTTP {response['status']} en {response['ms']:.1f} ms")
    finally:
        scale("ms-inventario", original)
        rollout("ms-inventario")


def readiness():
    original = kget("deployment", "catalogo-db")["spec"]["replicas"]
    before = snapshot()
    expect(original > 0 and len(before) == 3 and all(pod["ready"] for pod in before.values()), "catálogo y base deben comenzar disponibles")
    try:
        scale("catalogo-db", 0)

        def no_ready():
            after = snapshot()
            return after if after.keys() == before.keys() and all(not pod["ready"] for pod in after.values()) else None

        after = wait_check(no_ready, "los tres pods no pasaron a NotReady con la misma identidad")
        for uid, item in after.items():
            expect(item["restarts"] == before[uid]["restarts"], f"se reinició {item['name']}")
            code(http(f"http://{item['ip']}:8001/health/live"), 200)
            code(http(f"http://{item['ip']}:8001/health/ready"), 503)
    finally:
        scale("catalogo-db", original)
        rollout("catalogo-db")
        rollout("ms-catalogo")
    return "tres pods NotReady, readiness 503, liveness 200, mismos UID y reinicios; recuperación 3/3"


def metricas():
    url = "http://prometheus:9090/api/v1/query?" + urlencode({
        "query": 'count(up{job="mercadoandino",servicio="ms-catalogo"} == 1)'
    })

    def samples():
        response = http(url)
        if response["status"] != 200:
            return False
        rows = response["body"].get("data", {}).get("result", [])
        return len(rows) == 1 and float(rows[0]["value"][1]) == 3

    wait_check(samples, "Prometheus no detectó tres réplicas del catálogo", seconds=45)
    return "Prometheus reporta tres objetivos activos del catálogo"


def service_names(value):
    if isinstance(value, dict):
        if value.get("key") == "service.name":
            yield value["value"]["stringValue"]
        for child in value.values():
            yield from service_names(child)
    if isinstance(value, list):
        for child in value:
            yield from service_names(child)


def trace_services(trace):
    response = http(f"{TEMPO}/api/traces/{trace}", headers={"Accept": "application/json"})
    return set(service_names(response["body"])) if response["status"] == 200 else set()


def telemetria_catalogo():
    trace = secrets.token_hex(16)
    headers = {"traceparent": f"00-{trace}-{secrets.token_hex(8)}-01"}
    response = http(CATALOGO + PRODUCTOS, headers=headers)
    code(response, 200)
    expect(response["headers"].get("x-trace-id") == trace, "el catálogo no propagó el Trace ID de la petición")
    wait_check(
        lambda: "ms-catalogo" in trace_services(trace),
        f"Tempo no recibió la traza {trace} de catálogo", seconds=30,
    )
    query = urlencode({"query": f'{{k8s_namespace_name="{NS}"}} |= "{trace}"', "limit": 5})

    def log_exists():
        logs = http(f"{LOKI}/loki/api/v1/query_range?{query}")
        return logs["status"] == 200 and logs["body"].get("data", {}).get("result")

    wait_check(log_exists, f"Loki no registró el Trace ID {trace}", seconds=30)
    return f"Tempo y Loki correlacionados por Trace ID {trace}"


def traces(state):
    trace = state.get("trace")
    expect(trace, "el recorrido de compra no produjo un Trace ID verificable")

    def read_trace():
        names = trace_services(trace)
        return names if len(names) >= 3 else None

    names = wait_check(read_trace, f"Tempo no mostró tres servicios para la traza {trace}", seconds=30)
    expect(LOCUST_CSV, "defina E2E_LOCUST_CSV con el archivo *_stats.csv de Locust")
    with open(LOCUST_CSV, newline="", encoding="utf-8-sig") as data:
        rows = [row for row in csv.DictReader(data) if row.get("Name") == "Aggregated"]
    expect(len(rows) == 1 and int(rows[0]["Request Count"]) >= 10, "informe Locust sin muestra suficiente")
    failures = int(rows[0]["Failure Count"])
    expect(failures == 0, f"Locust registró {failures} solicitudes fallidas de catálogo")
    p95 = float(rows[0]["95%"])
    expect(p95 <= 300, f"p95 de Locust de {p95:g} ms sobre el SLO")
    return f"traza {trace} en {', '.join(sorted(names))}; Locust catálogo p95={p95:g} ms, 0 fallos"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--catalogo", action="store_true", help="revisa el catálogo y su parte reproducible de A12")
    options.add_argument("--completo", action="store_true", help="ejecuta las 12 verificaciones del sistema completo")
    args = parser.parse_args()
    if not CONTEXT.startswith("kind-"):
        parser.error("E2E_CONTEXT debe corresponder a un clúster kind de pruebas")
    state = {}
    services = ("ms-catalogo",) if args.catalogo else SERVICES
    if args.catalogo:
        checks = [
            ("01. clúster y arranque", nodes),
            ("02. catálogo con tres réplicas", lambda: replicas(services)),
            ("03. tamaño y UID de catálogo", lambda: images(services)),
            ("Contrato público y autenticación anónima del catálogo", catalog_contract),
            ("09. reemplazo de réplica bajo tráfico", replace_replica),
            ("11. readiness sin reinicios", readiness),
            ("Prometheus observa las tres réplicas", metricas),
            ("Correlación catálogo en Tempo y Loki", telemetria_catalogo),
        ]
    else:
        checks = [
            ("01. clúster y arranque", nodes),
            ("02. tres réplicas por servicio", lambda: replicas(services)),
            ("03. tamaño de imágenes y UID", lambda: images(services)),
            ("04. DNS interno de inventario", dns),
            ("05. compra y cancelación por Traefik", lambda: compra_y_cancelacion(state)),
            ("06. autenticación 401/403", autenticacion),
            ("07. rollout bajo tráfico", lambda: update(state)),
            ("08. reversión bajo tráfico", lambda: undo(state)),
            ("09. reemplazo de réplica bajo tráfico", replace_replica),
            ("10. caída de inventario y circuito de pedidos", dependency),
            ("11. readiness sin reinicios", readiness),
            ("12. traza en Tempo y SLO en Locust", lambda: traces(state)),
        ]
    failures = 0
    for label, check in checks:
        try:
            detail = check()
            print(f"PASS {label} · {detail}", flush=True)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
            failures += 1
            print(f"FAIL {label} · {error}", flush=True)
    print(f"{len(checks) - failures} PASS · {failures} FAIL")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
