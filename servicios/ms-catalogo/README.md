# ms-catalogo · MercadoAndino v3

**Estudiante:** Juan Camilo Malpica Silva · **Acción:** A01 · **Puerto:** 8001

## Cómo ejecutarlo

Con Python 3.13 y uv, desde esta carpeta:

```bash
uv sync --locked
uv run --locked pytest -q -p no:randomly --cov=app --cov-branch --cov-fail-under=80
uv run --locked pytest -q -p randomly --randomly-seed=312
uv run --locked uvicorn app.main:app --port 8001
```

## Imagen y despliegue en kind

Desde la raíz del repositorio, con Docker, PowerShell 7.2+, kind 0.32.0+ y kubectl:

```powershell
pwsh -NoProfile -File scripts/p3-kind.ps1 -Action All
pwsh -NoProfile -File scripts/p3-smoke.ps1 -ProbarBase -ProbarRollout -ProbarRecuperacion
```

El clúster `andino` usa Kubernetes 1.36.1. El despliegue inicia tres réplicas de `mercadoandino/ms-catalogo:1.0.0` en el namespace `mercadoandino`, con PostgreSQL persistente. El Service ClusterIP responde en `http://ms-catalogo:80` dentro del clúster. La configuración del servicio entra por ConfigMap y la conexión a PostgreSQL por un Secret generado al desplegar.

La sonda de inicio da hasta 60 segundos al proceso. Liveness comprueba el proceso cada 10 segundos. Readiness comprueba PostgreSQL cada dos segundos y retira del Service los pods sin acceso a la base. El despliegue progresivo conserva tres réplicas disponibles con `maxUnavailable: 0` y permite una adicional con `maxSurge: 1`.

`p3-smoke.ps1` verifica las tres réplicas a través del Service y guarda las salidas en `evidencias/p3/`. Con las opciones anteriores, también registra el tiempo de reemplazo de un pod, el estado de las sondas durante la caída controlada de la base y las lecturas durante el rollout y la reversión. Consulte las decisiones de [almacenamiento compartido](../../docs/adr/001-almacenamiento-compartido-catalogo.md) y [rollout](../../docs/adr/002-rollout-catalogo.md).

## Carga y evidencias

Para medir una réplica de kind, abra un port-forward en una terminal. Para medir el Service completo, ejecute Locust desde el clúster o mediante el perímetro del grupo.

```powershell
kubectl --context kind-andino -n mercadoandino port-forward svc/ms-catalogo 8001:80
```

Desde esta carpeta y en otra terminal, ejecute el escenario de listados y detalle de producto:

```powershell
uv run --locked locust -f locustfile.py --headless -u 35 -r 7 -t 45s --host http://127.0.0.1:8001 --csv locust-a01
```

El escenario valida el contenido de las respuestas. Registre el perfil de carga, los fallos y p50/p95/p99. Compare el p95 con 300 ms y el porcentaje de éxito observado con 99,5 %. La muestra corta describe el intervalo probado. El objetivo de disponibilidad se evalúa en una ventana de 30 días.

## Ámbitos de seguridad

| Ámbito | Rutas que protege | Qué pasa sin él |
|---|---|---|
| (público) | `GET /api/v1/productos`, `GET /api/v1/productos/{sku}`, `/health/live`, `/health/ready` | Acceso libre |
| `catalogo:escribir` | `POST`, `PUT`, `PATCH` de productos | `403 Forbidden` |
| `catalogo:eliminar` | `DELETE` (borrado lógico) y `POST .../restauracion` | `403 Forbidden` |

Sin cabecera `Authorization: Bearer` -> `401 Unauthorized` con `WWW-Authenticate: Bearer`.

## Persistencia y Resiliencia
- Repositorio SQL con PostgreSQL compartido en kind y SQLite en ejecución local. `CATALOGO_TIPO_REPOSITORIO=memoria` permite pruebas sin base externa.
- Borrado lógico (`activo=false`): el SKU sigue reservado (`409 Conflict` al recrear) y se recupera con `POST /api/v1/productos/{sku}/restauracion`.
- Mamparo (`asyncio.Semaphore`) en escrituras (`CATALOGO_MAMPARO_MAX_CONCURRENTES`): responde `503` con `Retry-After: 1` al saturarse.
- Kubernetes evalúa `/health/ready` con `SELECT 1`. La configuración de Consul del Parcial 2 sigue disponible para entornos que la usen.

## Observabilidad y SLI / SLO
- Registros JSON (`structlog`) con `request_id`, `trace_id`, `span_id` y censura de datos personales (Ley 1581 de 2012).
- Trazas OTLP (`BatchSpanProcessor`) con tramo manual `catalogo.crear`.
- Métricas (`/metrics`): `catalogo_productos_creados_total`, `catalogo_consulta_duracion_segundos`, `catalogo_productos_activos`.

| SLI | SLO (30 días) | Presupuesto de error |
|---|---|---|
| Proporción de peticiones sin 5xx | 99,5 % | (1 - 0,995) x 43 200 = **216 min** |
| Latencia p95 de lecturas | < 300 ms | - |

## Tabla de fallos (qué ve el cliente)

| Situación | Código | Detalle |
|---|---|---|
| Sin token o token inválido | `401` | `WWW-Authenticate: Bearer` |
| Token sin ámbito requerido | `403` | `{"detail": "Se requiere el ambito ..."}` |
| Producto no encontrado o inactivo | `404` | `{"detail": "El producto con SKU ..."}` |
| SKU duplicado o producto ya activo | `409` | `{"detail": "..."}` |
| `PATCH` vacío o `precio_min > precio_max` | `422` | `{"detail": "..."}` |
| Mamparo lleno | `503` | `Retry-After: 1` |
