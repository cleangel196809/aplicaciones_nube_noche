# Lista de verificación de producción · MercadoAndino v3

Autor: Andrés Camilo Cortés Vela (A11) · 6 de diciembre de 2026.

Cada casilla se marca **solo con evidencia** (comando, salida, prueba o archivo). La columna «Sistema» refleja lo que hay en `main` y en los PR abiertos; donde un servicio aún no lo cumple, se dice cuál. Al final, la **deuda técnica reconocida**.

Los archivos `NN-*.txt` citados están en `servicios/ms-pagos/evidencias/` (salidas reales del flujo de CI en kind).

Leyenda: ✅ cumplido con evidencia · 🟡 cumplido en parte o pendiente de su dueño · ❌ no cumplido.

## 1. Imagen y cadena de suministro

| Casilla | Evidencia | ms-pagos | Sistema |
|---|---|---|---|
| Dockerfile multietapa con `uv sync --frozen --no-dev` | `servicios/ms-pagos/Dockerfile` | ✅ | 🟡 A01, A02, A04-A06 |
| Imagen < 250 MB, versión fija, nunca `latest` | CI «Tamaño < 250 MB y usuario 10001»; `evidencias/01-imagen.txt` | ✅ | 🟡 |
| Corre como UID 10001 (no root) | `docker run --rm --entrypoint id IMG -u` → `10001` | ✅ | 🟡 |
| Sin secretos en las capas | `docker history --no-trunc` sin coincidencias (`01-imagen.txt`) | ✅ | 🟡 |
| CVE críticas/altas detienen el flujo | trivy en `.github/workflows/ms-pagos.yml` | ✅ | 🟡 A10 (todas las imágenes) |
| Imagen publicada por SHA del commit | paso «Publicar en GHCR» | ✅ | 🟡 |

## 2. Kubernetes

| Casilla | Evidencia | ms-pagos | Sistema |
|---|---|---|---|
| 3 réplicas `READY 3/3` | `kubectl get deploy` (`02-despliegue.txt`) | ✅ | 🟡 |
| `RollingUpdate` sin cortes y `rollout undo` demostrados con carga | `04-rollout-undo.txt` (5xx contados por Locust) | ✅ | 🟡 |
| Tres sondas; liveness no toca la base | `k8s/deployment.yaml`; `08-readiness.txt` (base caída: NotReady, sin reinicios) | ✅ | 🟡 |
| `requests` y `limits` en todos los contenedores | `k8s/deployment.yaml`, `k8s/base-datos.yaml` | ✅ | 🟡 |
| Configuración en ConfigMap, credenciales en Secret no versionado | `k8s/configmap.yaml`; `make secretos` | ✅ | 🟡 A07 (overlays) |
| Apagado elegante justificado | ADR-P3-02 de ms-pagos | ✅ | 🟡 |
| `PodDisruptionBudget` | `k8s/pdb.yaml` | ✅ | ❌ resto (no exigido) |
| `make cluster && make desplegar` desde un clúster limpio | job «Despliegue en kind» de CI | ✅ (servicio) | 🟡 sistema completo (A12) |

## 3. Pruebas y calidad

| Casilla | Evidencia | ms-pagos | Sistema |
|---|---|---|---|
| Cobertura de **ramas** ≥ 80 % | CI «Pruebas con cobertura de RAMAS» (98 %) | ✅ | 🟡 |
| Deterministas (orden fijo y aleatorio) | CI «Determinismo»; Schemathesis con `derandomize` | ✅ | 🟡 |
| Contrato con Schemathesis | `tests/test_p3_contrato_schemathesis.py` | ✅ | 🟡 A10 (seis servicios) |
| Resiliencia: circuito abierto | `tests/test_resiliencia_p2.py`; `07-circuito.txt` | ✅ | 🟡 |
| ruff, mypy, bandit, pip-audit sin hallazgos | job «Calidad y pruebas» | ✅ | 🟡 |

## 4. Operación y SLO

| Casilla | Evidencia | ms-pagos | Sistema |
|---|---|---|---|
| p50/p95/p99 con Locust frente al SLO | `06-locust-resumen.txt`; [`SLO.md`](SLO.md) §6 | ✅ | 🟡 |
| Experimento de caos con hipótesis y conclusión | `05-caos.txt` | ✅ | 🟡 A12 (sistema) |
| SLI calculado desde las métricas | `06-sli-metricas.txt` | ✅ | 🟡 Prometheus (A12) |
| Traza con 3 o más servicios | verificación 12 de `e2e-k8s.sh` | 🟡 | 🟡 A12 |

## 5. Seguridad

| Casilla | Evidencia | ms-pagos | Sistema |
|---|---|---|---|
| 401/403/2xx dentro del clúster | `03-seguridad.txt` | ✅ | 🟡 perímetro (A09) |
| Contenedor endurecido (`readOnlyRootFilesystem`, `drop ALL`, sin token de ServiceAccount) | `k8s/deployment.yaml`; [`SEGURIDAD.md`](SEGURIDAD.md) §5 | ✅ | 🟡 |
| `NetworkPolicy` | — | ❌ | ❌ (deuda D2) |

## 6. Deuda técnica reconocida

| Id | Deuda | Riesgo | Por qué se acepta hoy | Cómo se paga |
|---|---|---|---|---|
| D1 | Secret en base64, sin cifrado de etcd ni gestor externo | Quien lea Secret del namespace ve la contraseña de la base | kind de un solo usuario | Cifrado de etcd en reposo y un gestor externo con operador (extensión A07) |
| D2 | Sin `NetworkPolicy`: cualquier pod llega a `pagos-db:5432` | Movimiento lateral desde un pod comprometido | Mitigado por credencial por base y JWT en cada servicio; no hay prueba aún de que el CNI la aplique | Política «solo ms-pagos → pagos-db» y una verificación en `e2e-k8s.sh` |
| D3 | PostgreSQL de una réplica (punto único de falla de pagos) | Si cae, pagos responde 503 (readiness lo saca del Service) | Presupuesto de 86,4 min/mes y readiness evitan reinicios en cascada | Réplica de lectura o servicio gestionado |
| D4 | La base de `python:3.13-slim` trae CVE de Debian sin parche | trivy con `ignore-unfixed` no las bloquea | No hay versión corregida que instalar | Revisar en cada imagen nueva; evaluar distroless (ADR-010) |
| D5 | Las pruebas aisladas de ms-pagos en kind usan dobles de catálogo, inventario y Keycloak | Un cambio de contrato real no se vería en esa prueba | Los servicios reales no están en `main` | Contrato consumidor-productor (A10) y `e2e-k8s.sh` con el sistema completo (A12) |
| D6 | Reserva huérfana de idempotencia bloquea la clave 30 s | Un cliente que reintenta en ese lapso recibe 409 | Es preferible a un doble cobro | Ajustar el vencimiento con datos reales de duración |
