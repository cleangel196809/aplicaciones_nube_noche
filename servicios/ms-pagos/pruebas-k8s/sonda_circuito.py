"""Mide el circuito de UNA réplica de ms-pagos (se ejecuta dentro del clúster).

Cada réplica tiene su propio cortocircuito, así que la medición se hace contra un
pod concreto (``--url http://<ip-del-pod>:8004``) para ver cómo se abre.
Imprime: número de intento, código HTTP, segundos y detalle.
"""

import argparse
import time

import httpx

p = argparse.ArgumentParser()
p.add_argument("--url", required=True)
p.add_argument("--emisor", default="http://emisor-pruebas")
p.add_argument("--intentos", type=int, default=8)
a = p.parse_args()

token = httpx.post(f"{a.emisor}/token", params={"ambitos": "pagos:autorizar"}).json()[
    "access_token"
]
cuerpo = {"sku": "CAF-001", "unidades": 1, "medio_pago": "tarjeta"}
for i in range(1, a.intentos + 1):
    inicio = time.perf_counter()
    r = httpx.post(
        f"{a.url}/api/v1/autorizaciones",
        json=cuerpo,
        headers={"Authorization": f"Bearer {token}"},
        timeout=10,
    )
    s = time.perf_counter() - inicio
    detalle = r.json().get("detail", r.json().get("estado"))
    reintentar = r.headers.get("retry-after")
    print(f"intento {i}: HTTP {r.status_code} en {s:.3f} s · {detalle} · Retry-After={reintentar}")
