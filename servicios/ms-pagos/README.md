# ms-pagos · MercadoAndino (A03)

Servicio **core con llamadas salientes**: autoriza el pago de un pedido antes de confirmarlo. Consulta el precio en `ms-catalogo` y el disponible en `ms-inventario`.

| Dato | Valor |
|---|---|
| Puerto | `8004` |
| Prefijo de variables | `PAGOS_` |
| Provee a | `ms-pedidos` |
| Consume | `ms-catalogo`, `ms-inventario` |

## Proyecto final (Corte 3): de código a Kubernetes

> Evidencia real: el flujo **ms-pagos** de GitHub Actions (`.github/workflows/ms-pagos.yml`) construye, escanea y despliega en kind, y deja las salidas en el artefacto `evidencias-ms-pagos-kind`. Las cifras de abajo salen de esa ejecución.

| Dimensión | Qué hay | Dónde |
|---|---|---|
| F1 · Imagen | Multietapa (`uv sync --frozen --no-dev`), `python:3.13-slim`, UID **10001**, `CMD` en forma exec, `HEALTHCHECK` sobre `/health/live`, versión fija `1.0.0`, `.dockerignore` | `Dockerfile`, `.dockerignore` |
| F2 · Kubernetes | 3 réplicas, `RollingUpdate` (`maxUnavailable: 0`, `maxSurge: 1`), 3 sondas, `requests/limits`, `ConfigMap` + `Secret`, `Service` ClusterIP, `PodDisruptionBudget`, PostgreSQL propio | `k8s/` |
| F3 · Pruebas | Unitarias con dobles en memoria, integración con `httpx.AsyncClient` + `ASGITransport`, contrato con **Schemathesis**, idempotencia entre réplicas (SQLite y **PostgreSQL** real en CI), 409 con contenido | `tests/test_p3_*.py` |
| F4 · Calidad y CI | ruff, mypy, bandit, pip-audit sin hallazgos; cobertura de **ramas** ≥ 80 % (medida: 98 %); construir → trivy → publicar en GHCR por SHA | `.github/workflows/ms-pagos.yml` |
| F5 · Operación | Locust (p50/p95/p99 frente al SLO), caos con `kubectl delete pod`, circuito abierto y recuperación, readiness sin reinicios | `scripts/evidencias-k8s.sh`, `carga/locustfile.py` |
| F6 · Decisiones | [ADR-P3-01 · Reservar la Idempotency-Key en la base compartida](docs/adr/ADR-P3-01-reserva-idempotencia.md) · [ADR-P3-02 · Apagado elegante de 25 s](docs/adr/ADR-P3-02-apagado-elegante.md) | `docs/adr/` |

### Resultados medidos (CI, corrida del 10 de diciembre, commit 867b5de)

Salidas completas en [`evidencias/`](evidencias/), copiadas del job «Despliegue en kind y evidencias».

| Prueba | Resultado |
|---|---|
| Imagen | < 250 MB, `id -u` = 10001, trivy sin CVE CRITICAL/HIGH con parche, publicada en GHCR por SHA |
| Seguridad dentro del clúster | sin token **401**, sin ámbito **403**, con `pagos:autorizar` **201** (token propagado a inventario) |
| `set image 1.0.1` + `rollout undo` con 30 usuarios | **24 647** peticiones, **0 fallos, 0 respuestas 5xx**; p95 21 ms |
| Caos: `kubectl delete pod` con 30 usuarios | 3/3 réplicas listas de nuevo a los **8 s**; 14 906 peticiones, **0 fallos** |
| Locust, 50 usuarios, 3 min | **45 810** peticiones, 0 fallos; p50 **10 ms**, p95 **90 ms**, p99 **180 ms** → cumple p95 < 300 ms |
| SLI desde `/metrics` (3 réplicas) | latencia 99,923 % bajo 300 ms (objetivo 95 %); disponibilidad 100 % sin 5xx (objetivo 99,8 %) |
| PostgreSQL en 0 réplicas | pods `NotReady`, `REINICIOS` sin cambio; vuelven solos |
| Circuito con inventario en 0 réplicas | **Hallazgo:** el circuito no se abrió en 8 intentos (~3 s cada uno). Con 0 réplicas la conexión no se rechaza: se queda colgada hasta agotar el presupuesto (`TimeoutError`), y ese caso no contaba como fallo. **Corregido** en `app/resiliencia.py` con la prueba `test_presupuesto_agotado_cuenta_como_fallo_y_abre_el_circuito`. Con inventario de vuelta: 201 en 14 ms |

### De cero a clúster (comandos exactos)

Requiere Docker, kind, kubectl y `make` (en Windows: Git Bash o WSL).

```bash
cd servicios/ms-pagos
make cluster              # kind create cluster --name andino + namespace mercadoandino
make desplegar            # construye las imágenes, kind load, Secret aleatorio, PostgreSQL, simuladores y ms-pagos
make probar               # pytest con cobertura de ramas >= 80 %, en orden fijo y aleatorio
make calidad              # ruff, mypy, bandit, pip-audit
make imagen VERSION=1.0.1 && kind load docker-image mercadoandino/ms-pagos:1.0.1 --name andino
make evidencias           # rollout/undo con carga, caos, Locust, SLI desde /metrics, circuito y readiness
```

`k8s/pruebas/` despliega **dobles de prueba** con los mismos nombres de Service que los servicios reales (`ms-catalogo`, `ms-inventario`) y un emisor de tokens RS256 que reemplaza a Keycloak. Cuando A01, A02 y A08 estén en el clúster, ms-pagos no cambia nada: solo se dejan de aplicar esos dobles y se apunta `PAGOS_JWKS_URL` a Keycloak.

### Decisiones que el revisor debe conocer

- **Un rollout nunca duplica un cobro.** Durante un `RollingUpdate` conviven pods viejos y nuevos, y un reintento puede caer en otro pod. Antes, el candado era solo de proceso. Ahora la `Idempotency-Key` se **reserva en PostgreSQL antes de cobrar**: la clave primaria decide qué pod se queda con ella; el otro devuelve el mismo pago o `409` con `Retry-After: 1`. Si el cobro falla (402, 409, 503), la reserva se libera. Prueba: `tests/test_p3_idempotencia_replicas.py` (dos «pods» contra la misma base, también con PostgreSQL real en CI).
- **Apagado elegante.** `terminationGracePeriodSeconds: 30` = `preStop` 5 s (el Service deja de enviar tráfico) + `PAGOS_APAGADO_SEGUNDOS=20` (uvicorn termina las autorizaciones en curso) + 5 s de margen. Con `CMD` en forma exec, Python es el PID 1 y recibe el `SIGTERM`.
- **Liveness no toca la base; readiness sí.** Con PostgreSQL caído, los 3 pods quedan `NotReady` (salen del Service) y `RESTARTS` no cambia: reiniciarlos no arreglaría la base.
- **Schemathesis encontró 3 defectos reales**, ya corregidos: un SKU con caracteres de control producía **500** (ahora `pattern` en el esquema y `quote()` en la URL); el listado ignoraba parámetros desconocidos (`?limit=` en vez de `?limite=`, ahora 422); y `limite` no tenía máximo en el contrato (ahora `le=100`).

## Estado

### Parcial 2 (entregado)

- [x] D1 · CRUD: listado filtrado con `X-Total-Count`, `/eventos` de auditoría, anulación idempotente con un solo evento y `DELETE` → `405` con `Allow`
- [x] D2 · Persistencia: repositorio SQL (SQLModel + SQLite) para autorizaciones, eventos y claves de idempotencia; la idempotencia sobrevive al reinicio; `/health/ready` toca la base
- [x] D3 · Reintento con jitter solo en GET (tenacity), cortocircuito por dependencia (pybreaker), mamparo, readiness registrada en Consul
- [x] D4 · Observabilidad: registros JSON correlacionados y censurados, trazas OpenTelemetry con tramo manual `pagos.autorizar`, tres métricas en `/metrics`, SLI/SLO
- [x] D5 · Seguridad: JWT RS256 contra el JWKS de Keycloak, ámbitos `pagos:*`, `sub` del token en los eventos, token del usuario reenviado a inventario

### Parcial 1

- [x] Esqueleto en capas, `/health`, `/diagnostico`, `/openapi.json`, `/docs`
- [x] Configuración con `pydantic-settings` y fallo temprano
- [x] Cliente `httpx.AsyncClient` único en el `lifespan` con los cuatro timeouts y límites
- [x] Middleware de registros JSON (`ruta`, `estado`, `duracion_ms`)
- [x] `POST /api/v1/autorizaciones` con `asyncio.gather` e idempotencia (`Idempotency-Key`)
- [x] `GET /api/v1/autorizaciones/{id}` y `PUT .../anulacion` idempotente
- [x] Traducción de fallos 404 / 409 / 402 / 502 / 503 / 504 con el nombre del servicio
- [x] Evidencia de los cinco criterios del Laboratorio 3

## Contrato

| Método | Ruta | Éxito | Errores |
|---|---|---|---|
| GET | `/health`, `/diagnostico` | 200 | — |
| POST | `/api/v1/autorizaciones` (`sku` 3–20, `unidades` 1–1000, `medio_pago` ∈ `tarjeta`/`pse`/`efectivo`, `reserva_id` opcional). Cabecera opcional `Idempotency-Key` | 201 + `Location` | 402, 404, 409, 422, 502, 503, 504 |
| GET | `/api/v1/autorizaciones/{autorizacion_id}` | 200 | 404 |
| PUT | `/api/v1/autorizaciones/{autorizacion_id}/anulacion` | 200 `estado:"ANULADA"` (idempotente, un solo evento) | 404 |
| GET | `/api/v1/autorizaciones?estado=&sku=&limite=&desplazamiento=` | 200 + `X-Total-Count` (más recientes primero) | 422 |
| GET | `/api/v1/autorizaciones/{autorizacion_id}/eventos` | 200 historial `[{estado, fecha, sub}]` | 404 |
| DELETE | `/api/v1/autorizaciones/{autorizacion_id}` | — | 405 con `Allow: GET` (los pagos no se borran, se anulan) |
| GET | `/health/live` · `/health/ready` | 200 (`ready` toca la base) | 503 si la base no responde |

Dependencias consumidas: `GET {PAGOS_URL_CATALOGO}/productos/{sku}` (campo `precio`) y `GET {PAGOS_URL_INVENTARIO}/existencias/{sku}` (campo `disponible`). Con `reserva_id` solo se consulta el catálogo.

## Flujo de `POST /api/v1/autorizaciones`

1. Si la `Idempotency-Key` ya se usó, devuelve la misma autorización (201, cabecera `Idempotent-Replayed: true`) sin llamar a nadie.
2. Consulta precio y disponible **en paralelo** (`asyncio.gather`).
3. `disponible < unidades` → `409` con `sku`, `solicitado` y `disponible`.
4. `total = precio × unidades` con `Decimal` y 2 decimales; si supera `PAGOS_MONTO_MAXIMO` → `402`.
5. Guarda y responde `201` con `estado:"AUTORIZADA"`.

| Fallo de la dependencia | Respuesta |
|---|---|
| Conexión rechazada, sin DNS o sin conectar en 2 s | `503 {"detail":"<servicio> no disponible"}` |
| Conectó pero no respondió en 3 s | `504 {"detail":"<servicio> no respondio"}` |
| Respondió 5xx | `502 {"detail":"<servicio> respondio mal"}` |
| Respondió 404 | `404 {"detail":"No existe el producto con SKU X"}` |

## Observabilidad

| Señal | Qué se emite | Dónde se ve |
|---|---|---|
| Registros | JSON por salida estándar con `servicio`, `request_id`, `trace_id`, `span_id`, `ruta`, `estado`, `duracion_ms`. Se respeta el `X-Request-Id` recibido o se crea uno, y se devuelve en la respuesta. Un filtro reemplaza por `***` tokens, `authorization`, `tarjeta`, `cvv`, documentos, correos y teléfonos | Loki |
| Trazas | OpenTelemetry con `service.name=ms-pagos`, `service.version=2.0.0`, `deployment.environment=<entorno>`. Tramo del servidor → tramo manual **`pagos.autorizar`** (atributos `pago.medio_pago`, `pago.unidades`, `pago.resultado`...) → tramos hijos de las llamadas a catálogo e inventario (httpx instrumentado, propaga `traceparent`). Se exportan por OTLP/gRPC si hay `PAGOS_OTLP_ENDPOINT` | Tempo |
| Métricas | Las de HTTP de OpenTelemetry (`http_server_request_duration_seconds`, etiquetadas con la plantilla `http_route`, no con el id) y las tres propias: `pagos_autorizaciones_total{resultado}` (contador), `pagos_autorizacion_duracion_segundos` (histograma, fronteras en segundos con 0,3 s), `pagos_autorizaciones_en_curso` (sube y baja). `resultado` ∈ `autorizada`, `repetida`, `rechazada`, `sin_stock`, `no_encontrado`, `error_dependencia`: nunca `sku`, ids ni usuarios | `GET /metrics` → Prometheus |

## SLI y SLO

| SLI | Cómo se mide (PromQL) | SLO (30 días) | Presupuesto de error |
|---|---|---|---|
| Disponibilidad: proporción de autorizaciones que no terminan en 5xx | `1 - sum(rate(http_server_request_duration_seconds_count{http_route="/api/v1/autorizaciones",http_response_status_code=~"5.."}[30d])) / sum(rate(http_server_request_duration_seconds_count{http_route="/api/v1/autorizaciones"}[30d]))` | **99,8 %** | (1 − 0,998) × 43 200 min = **86,4 min/mes** |
| Latencia: proporción de autorizaciones resueltas en menos de 300 ms | `sum(rate(pagos_autorizacion_duracion_segundos_bucket{le="0.3"}[30d])) / sum(rate(pagos_autorizacion_duracion_segundos_count[30d]))` | **95 %** | 5 % de las autorizaciones pueden superar 300 ms |

- **Por qué 99,8 % y no más:** es el valor acordado con A06 (`docs/DISPONIBILIDAD.md` §7) y con A11 (`docs/SLO.md`). ms-pagos depende en serie de catálogo (99,95 %) e inventario (99,9 %): sus dependencias solas dan 0,9995 × 0,999 ≈ 99,85 %, así que prometer más que eso sería prometer lo que no controlamos.
- **Por qué 300 ms y no 800 ms:** ms-pagos no llama a ninguna pasarela externa (autoriza con `PAGOS_MONTO_MAXIMO`); medido en local tarda 20–40 ms. Ver `docs/SLO.md` §2.
- **Qué cuenta como malo:** un 503 por circuito abierto **sí** consume presupuesto (el cliente no pudo pagar). Un 402, 404 o 409 **no**: son respuestas correctas del negocio.
- **Si se agota el presupuesto:** se congelan los despliegues de funcionalidades y el equipo prioriza la confiabilidad (alerta sugerida: consumo del 50 % del presupuesto en 7 días).

## Ámbitos de seguridad

Audiencia `mercadoandino-api`, emisor `http://localhost:8090/realms/mercadoandino`, algoritmo fijado a `RS256` (se rechazan `alg=none` y HS256).

| Ámbito | Operaciones que protege |
|---|---|
| `pagos:autorizar` | `POST /api/v1/autorizaciones` |
| `pagos:leer` | `GET /api/v1/autorizaciones`, `GET /{id}`, `GET /{id}/eventos` |
| `pagos:anular` | `PUT /api/v1/autorizaciones/{id}/anulacion` |
| (público) | `/health`, `/health/live`, `/health/ready`, `/diagnostico`, `/docs` |

- Sin token o con token inválido → `401` con `WWW-Authenticate`. Sin el ámbito → `403 {"detail":"Se requiere el ambito pagos:..."}`.
- `autorizada_por` y `anulada_por` (campo `sub` de `/eventos`) salen de la reclamación `sub` del token.
- El token del usuario se reenvía **solo** a ms-inventario (exige `inventario:leer`); catálogo es público. Si inventario lo rechaza → `403 "ms-inventario rechazó el acceso con el token del usuario"`.
- `PAGOS_SEGURIDAD_ACTIVA=false` solo se acepta con `PAGOS_ENTORNO` `local` o `test`: en `dev` o `prod` el servicio no arranca.

## Resiliencia

| Mecanismo | Comportamiento |
|---|---|
| Reintento (tenacity) | Solo en los GET a catálogo e inventario, solo ante errores de red; hasta `PAGOS_REINTENTOS_MAX` intentos con espera exponencial + jitter; todo dentro de un presupuesto de `PAGOS_TIMEOUT_READ` (3 s) |
| Cortocircuito (pybreaker) | Uno **por dependencia**. Tras `PAGOS_BREAKER_FALLOS` fallos (red, timeout o 5xx; nunca 4xx) responde `503 "<servicio> no disponible (circuito abierto)"` en milisegundos con `Retry-After`; se cierra tras `PAGOS_BREAKER_RESET_SEGUNDOS` |
| Mamparo | Máximo `PAGOS_MAMPARO_MAX_CONCURRENTES` autorizaciones simultáneas; si está lleno → `503` + `Retry-After: 1` |
| Consul | Si hay `CONSUL_URL`, se registra al arrancar con la comprobación **`/health/ready`** e id `nombre-host-puerto`, y se cancela al apagar. Si Consul no responde, el servicio arranca igual |

## Estructura

```
app/
├── main.py            # lifespan, middleware, manejadores de errores, routers
├── dominio.py         # entidad Autorizacion (nunca sale por HTTP)
├── config.py          # Configuracion(BaseSettings) + get_configuracion()
├── dependencias.py    # ConfigDep, HttpDep, ServicioDep (arma el caso de uso)
├── esquemas.py        # contrato HTTP
├── errores.py         # excepciones de dominio (sin HTTPException)
├── rutas/             # solo traducen HTTP
├── servicios/         # casos de uso (no importa el framework web)
├── repositorios/      # Protocol + memoria
└── clientes/          # llamadas a ms-catalogo y ms-inventario
```

## Ejecutar en local

Requisitos: Python 3.13 y [`uv`](https://docs.astral.sh/uv/).

```bash
cd servicios/ms-pagos
uv sync
cp .env.example .env          # opcional
uv run python -m app                    # puerto de PUERTO_SERVICIO (defecto 8004)
```

- Salud: http://localhost:8004/health
- Documentación: http://localhost:8004/docs

## Pruebas

```bash
uv run pytest -q                                  # rápido
make probar                                       # con cobertura de ramas, orden fijo y aleatorio
```

## Docker

```bash
docker build -t mercadoandino/ms-pagos:1.0.0 .
docker image ls mercadoandino/ms-pagos            # < 250 MB
docker run --rm --entrypoint id mercadoandino/ms-pagos:1.0.0 -u   # 10001
docker run --rm -p 8004:8004 -e PAGOS_ENTORNO=local -e PAGOS_SEGURIDAD_ACTIVA=false mercadoandino/ms-pagos:1.0.0
# otro puerto, sin recompilar:
docker run --rm -p 8014:8014 -e PUERTO_SERVICIO=8014 -e PAGOS_ENTORNO=local -e PAGOS_SEGURIDAD_ACTIVA=false mercadoandino/ms-pagos:1.0.0
```

## Configuración

| Variable | Defecto | Descripción |
|---|---|---|
| `PUERTO_SERVICIO` (o `PAGOS_PUERTO`) | `8004` | Puerto de escucha; no está fijo en el código ni en el `Dockerfile` |
| `PAGOS_TIPO_REPOSITORIO` | `sql` | `sql` o `memoria` (las pruebas usan `memoria`) |
| `PAGOS_URL_BD` | `sqlite:///./data/ms-pagos.db` | Base propia de ms-pagos (carpeta `data/` ignorada por Git) |
| `PAGOS_PAGINA_TAMANO_MAXIMO` | `100` | Tope de `limite` en el listado (1–200) |
| `PAGOS_SEGURIDAD_ACTIVA` | `true` | Valida tokens. `false` solo en `local`/`test` |
| `PAGOS_JWKS_URL` · `PAGOS_EMISOR` · `PAGOS_AUDIENCIA` | los del realm `mercadoandino` | Validación del JWT |
| `PAGOS_OTLP_ENDPOINT` | vacío | Collector OTLP/gRPC (p. ej. `http://otel-collector:4317`). Vacío: las trazas se generan (los registros llevan `trace_id`) pero no se exportan |
| `PAGOS_REINTENTOS_MAX` | `3` | 1 a 5 |
| `PAGOS_BREAKER_FALLOS` · `PAGOS_BREAKER_RESET_SEGUNDOS` | `5` · `30` | Cortocircuito |
| `PAGOS_MAMPARO_MAX_CONCURRENTES` | `20` | Mamparo |
| `CONSUL_URL` · `NOMBRE_SERVICIO` · `HOST_ANUNCIADO` · `PESO_SERVICIO` | vacío · `ms-pagos` · `ms-pagos` · `1` | Registro en Consul (sin `CONSUL_URL` no se registra) |
| `PAGOS_ENTORNO` | `local` | `local`, `dev`, `test` o `prod` (en `prod` se apaga `/docs`) |
| `PAGOS_NIVEL_LOG` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` (se normaliza a mayúsculas) |
| `PAGOS_DOCS_HABILITADA` | `true` | Publica `/docs` |
| `PAGOS_MODO_DESCUBRIMIENTO` | `estatico` | `estatico` o `consul` |
| `PAGOS_URL_CATALOGO` | `http://localhost:8001/api/v1` | Solo en modo `estatico` |
| `PAGOS_URL_INVENTARIO` | `http://localhost:8002/api/v1` | Solo en modo `estatico` |
| `PAGOS_MONTO_MAXIMO` | `1000000.00` | Un total mayor se rechaza con `402` |
| `PAGOS_CARGAR_DATOS_EJEMPLO` | `false` | Datos semilla |
| `PAGOS_TIMEOUT_CONNECT` / `_READ` / `_WRITE` / `_POOL` | `2.0` / `3.0` / `2.0` / `1.0` | Relojes del cliente HTTP (segundos) |

Un valor inválido (por ejemplo `PAGOS_NIVEL_LOG=CHISME` o `PAGOS_MONTO_MAXIMO=0`) impide el arranque con `ValidationError`.

## Evidencia Parcial 2 · Observabilidad

Servidor real, cuatro autorizaciones (2 autorizadas, 1 rechazada por monto, 1 sin stock). Línea de registro de la primera, enviada con `X-Request-Id: demo-p2-001`:

```json
{"ruta": "/api/v1/autorizaciones", "metodo": "POST", "estado": 201, "duracion_ms": 35.45, "event": "peticion",
 "trace_id": "ad16f920b9c35352623362f04bce07ff", "servicio": "ms-pagos", "span_id": "ca0ce143accae305",
 "request_id": "demo-p2-001", "level": "info", "timestamp": "2026-11-28T00:04:15.407427Z"}
```

`curl -s localhost:8004/metrics | grep ^pagos_` (se omiten las demás fronteras del histograma):

```text
pagos_autorizaciones_en_curso{} 0.0
pagos_autorizaciones_total{resultado="autorizada"} 2.0
pagos_autorizaciones_total{resultado="rechazada"} 1.0
pagos_autorizaciones_total{resultado="sin_stock"} 1.0
pagos_autorizacion_duracion_segundos_bucket{le="0.3",resultado="autorizada"} 2.0
pagos_autorizacion_duracion_segundos_count{resultado="autorizada"} 2.0
pagos_autorizacion_duracion_segundos_sum{resultado="autorizada"} 0.0426
```

Árbol de tramos de una autorización (mismo `trace_id`; lo verifica `tests/test_observabilidad_p2.py::test_traza_completa_pagos_catalogo_inventario`):

```text
POST /api/v1/autorizaciones                       7.0 ms   http.status_code=201
└─ pagos.autorizar                                2.0 ms   pago.medio_pago=tarjeta pago.unidades=2 pago.resultado=autorizada
   ├─ GET http://localhost:8001/api/v1/productos/CAF-001     200
   └─ GET http://localhost:8002/api/v1/existencias/CAF-001   200
```

Con `docker compose -f docker-compose.yml -f compose.obs.yaml up` (A12) y `PAGOS_OTLP_ENDPOINT=http://otel-collector:4317`, la misma traza se consulta en Tempo (Grafana :3000).

## Evidencia Parcial 2 · Seguridad y resiliencia

Servidor real con `PAGOS_SEGURIDAD_ACTIVA=true`, un JWKS local que imita a Keycloak y tokens RS256 firmados para tres usuarios.

```text
# Sin token
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer
{"detail":"Falta la cabecera Authorization: Bearer"}

# luis.auditor (solo pagos:leer) intenta autorizar
{"detail":"Se requiere el ambito pagos:autorizar"}                     HTTP 403

# ana.cliente (pagos:autorizar)
{"autorizacion_id":"8d556755-...","estado":"AUTORIZADA", ...}             HTTP 201

# omar.operador anula → HTTP 200. Eventos (autorizada_por / anulada_por):
[{"estado":"AUTORIZADA","sub":"ana.cliente", ...},{"estado":"ANULADA","sub":"omar.operador", ...}]
```

Se apaga ms-inventario con `PAGOS_BREAKER_FALLOS=3` y `PAGOS_BREAKER_RESET_SEGUNDOS=10`:

```text
# curl 1   HTTP 503 en 0.87 s   {"detail":"ms-inventario no disponible"}                      retry-after: 5
# curl 2   HTTP 503 en 0.91 s   {"detail":"ms-inventario no disponible"}                      retry-after: 5
# curl 3   HTTP 503 en 0.78 s   {"detail":"ms-inventario no disponible (circuito abierto)"}   retry-after: 10
# curl 4   HTTP 503 en 0.004 s  {"detail":"ms-inventario no disponible (circuito abierto)"}   retry-after: 10
# se reenciende ms-inventario y pasan 10 s
# curl 5   HTTP 201 en 0.02 s   circuito cerrado de nuevo
```

Con el circuito cerrado y la dependencia caída responde en < 1 s (presupuesto 4 s); con el circuito abierto, en milisegundos y sin tocar la red.

> Nota sobre `verificar_parcial2.sh`: si se ejecuta en una copia local que tiene `servicios/ms-pagos/.venv`, marca un falso `[ERROR]` en `jwt/jwks_client.py` (código de la librería PyJWT, no del servicio). `.venv` está en `.gitignore` y no se versiona; en una copia limpia la regla da `[OK]`.

## Evidencia Parcial 2 · CRUD y persistencia

Servidor real con SQLite y dependencias simuladas (`scripts/dependencias_simuladas.py`).

```text
# 1) Autorizar con Idempotency-Key
POST /api/v1/autorizaciones  Idempotency-Key: pedido-p2-001
{"autorizacion_id":"0a793eca-a57e-4d10-8103-5f71150de124", ..., "estado":"AUTORIZADA"}   HTTP 201

# 2) Se detiene el proceso y se vuelve a arrancar (memoria vacía, misma base)

# 3) Misma clave tras el reinicio → mismo autorizacion_id, sin volver a cobrar
HTTP/1.1 201 Created
idempotent-replayed: true
{"autorizacion_id":"0a793eca-a57e-4d10-8103-5f71150de124", ...}

# 4) Listado filtrado
GET /api/v1/autorizaciones?sku=CAF-001&limite=10      HTTP 200   x-total-count: 1

# 5) Anular dos veces → 200 y 200, estado ANULADA

# 6) Eventos: un solo ANULADA
[{"estado":"AUTORIZADA","fecha":"2026-11-26T00:04:18.947466Z","sub":"anonimo"},
 {"estado":"ANULADA","fecha":"2026-11-26T00:04:25.049996Z","sub":"anonimo"}]

# 7) DELETE
HTTP/1.1 405 Method Not Allowed
allow: GET
{"detail":"Los pagos no se borran: use PUT /api/v1/autorizaciones/0a79.../anulacion"}

# 8) Readiness
{"estado":"lista","servicio":"ms-pagos"}   HTTP 200
```

`sub` vale `anonimo` hasta que se active la validación de tokens (D5); entonces será el usuario del JWT.

## Evidencia (Laboratorio 3)

Obtenida con ms-pagos real y las dependencias simuladas de `scripts/dependencias_simuladas.py` (datos semilla de `CONVENCIONES.md`).

Para reproducirla, en tres terminales dentro de `servicios/ms-pagos`:

```bash
uv run python scripts/dependencias_simuladas.py catalogo     # 8001
uv run python scripts/dependencias_simuladas.py inventario   # 8002
uv run python -m app
```

**1. Salud**

```text
$ curl -s localhost:8004/health
{"estado":"activo","servicio":"ms-pagos"}
```

**2. Autorización válida**

```text
$ curl -s -X POST localhost:8004/api/v1/autorizaciones -H "Content-Type: application/json" \
    -H "Idempotency-Key: pedido-001" -d '{"sku":"CAF-001","unidades":2,"medio_pago":"tarjeta"}'
{"autorizacion_id":"79c0f18d-b10f-4abb-aba4-cc5bcab81e28","sku":"CAF-001","unidades":2,"total":77000.0,"medio_pago":"tarjeta","reserva_id":null,"estado":"AUTORIZADA"}
HTTP 201
```

**3. Reintento con la misma clave** (mismo `autorizacion_id`, sin repetir el efecto)

```text
{"autorizacion_id":"79c0f18d-b10f-4abb-aba4-cc5bcab81e28","sku":"CAF-001","unidades":2,"total":77000.0,"medio_pago":"tarjeta","reserva_id":null,"estado":"AUTORIZADA"}
HTTP 201
```

**4. Unidades superiores al disponible**

```text
$ curl -s -X POST localhost:8004/api/v1/autorizaciones -H "Content-Type: application/json" \
    -d '{"sku":"CAF-001","unidades":101,"medio_pago":"pse"}'
{"detail":"Stock insuficiente para CAF-001","sku":"CAF-001","solicitado":101,"disponible":100}
HTTP 409
```

**5. ms-inventario apagado → 503 en menos de 4 s**

```text
$ curl -s -w "\nHTTP %{http_code} en %{time_total}s\n" -X POST localhost:8004/api/v1/autorizaciones \
    -H "Content-Type: application/json" -d '{"sku":"CAF-001","unidades":1,"medio_pago":"pse"}'
{"detail":"ms-inventario no disponible"}
HTTP 503 en 0.005150s
```

**Otras reglas**

```text
# SKU inexistente
{"detail":"No existe el producto con SKU ZZZ-999"}                       HTTP 404
# Total mayor que PAGOS_MONTO_MAXIMO (30 x 38500 = 1155000 > 1000000)
{"detail":"Pago rechazado","estado":"RECHAZADA"}                          HTTP 402
# Anulación repetida (idempotente)
PUT /api/v1/autorizaciones/{id}/anulacion  → 200 "estado":"ANULADA"   (dos veces)
```

**Pruebas**

```text
$ uv run pytest -q
78 passed
```

Cubren: 201, 402, 404, 409, 422, idempotencia, GET, anulación idempotente, 502/503/504 con `httpx.MockTransport`, ejecución en paralelo (`gather`) y 503 en menos de 4 s contra un puerto real cerrado.
