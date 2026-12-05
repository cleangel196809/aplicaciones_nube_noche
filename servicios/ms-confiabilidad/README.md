# ms-confiabilidad · MercadoAndino v3

**Estudiante:** Carlos Andrés Wilches Guerra · **Acción:** A06 · **Puerto:** 8005 · **Prefijo de configuración:** `CONFIABILIDAD_` · **Imagen:** `mercadoandino/ms-confiabilidad:1.0.0`

Servicio **core** que calcula disponibilidad, MTBF, presupuesto de error y latencia (Parcial 1) y
guarda **escenarios** con CRUD completo para comparar ideas como «¿y si pagos tuviera dos réplicas?»
(Parcial 2). En el Parcial 3 corre en Kubernetes con **tres réplicas, su propia base PostgreSQL y
un HPA de 3 a 6**, y se usa a sí mismo para comparar la disponibilidad que predice con la que se
midió en el clúster.

Es el único servicio real del clúster por ahora: los otros cinco y Keycloak son simuladores con el
mismo contrato (ADR-0004 en `docs/adr/`), que llegan con el
PR de A10.

## Parcial 3 de un vistazo

| Fase | Lo que pide la ficha | Dónde está | Evidencia |
|---|---|---|---|
| **F1** Imagen | Multietapa, menos de 250 MB, uid 10001, `CMD` exec, `HEALTHCHECK`, compose con `depends_on` por salud | [`Dockerfile`](Dockerfile), [`docker-compose.yml`](../../docker-compose.yml) | 215,5 MB, `id -u` = 10001, trivy en 0 ([imagen.txt](../../docs/evidencias/ms-confiabilidad/p3/imagen.txt), [compose.txt](../../docs/evidencias/ms-confiabilidad/p3/compose.txt)) |
| **F2** Kubernetes | Deployment ×3 con RollingUpdate, ConfigMap `CONFIABILIDAD_*`, Secret, ClusterIP, 3 sondas, persistencia, HPA 3–6 | [`k8s/`](k8s/) | `rollout status` y `rollout undo` con carga ([rollout.txt](../../docs/evidencias/ms-confiabilidad/p3/rollout.txt)); persistencia ([vivo.txt](../../docs/evidencias/ms-confiabilidad/p3/vivo.txt)) |
| **F3** Pruebas | Repositorio falso, `httpx.AsyncClient`, Schemathesis, SLO = 100 %, MTBF = 0, propiedades | [`tests/`](tests/) | 147 pruebas en verde en los dos órdenes ([calidad.txt](../../docs/evidencias/ms-confiabilidad/p3/calidad.txt)) |
| **F4** Calidad y CI | ruff, mypy, bandit, pip-audit, cobertura de ramas ≥ 80 %; en la CI: build, trivy y etiqueta por SHA | `.github/workflows/calidad.yml` (PR de A10) | 95,88 % de ramas, cero hallazgos |
| **F5** Medición | Disponibilidad medida frente a la que calcula el propio servicio; p95 de Locust frente al SLO | `make carga`, `make caos` (raíz) | [carga.txt](../../docs/evidencias/ms-confiabilidad/p3/carga.txt), [caos-e3.md](../../docs/evidencias/ms-confiabilidad/p3/caos-e3.md) |
| **F6** Documentación | README con comandos y salidas, ADR | este archivo, [`docs/adr/`](../../docs/adr/) | ADR 0003, 0013, 0014, 0016 y 0017 |

## Cómo ejecutarlo

**Local, sin Docker** (repositorio en memoria o SQLite):

```bash
uv sync --frozen
uv run pytest -q -p no:randomly --cov=app --cov-branch --cov-fail-under=80   # 147 pruebas
CONFIABILIDAD_ENTORNO=local CONFIABILIDAD_SEGURIDAD_ACTIVA=false uv run uvicorn app.main:app --port 8005
```

**Con Docker Compose** (la imagen real y PostgreSQL), desde la raíz del repositorio:

```bash
bash servicios/ms-confiabilidad/scripts/preparar_env.sh   # env/*.env con una clave aleatoria, nunca se versionan
docker compose up -d ms-confiabilidad                      # primero la base y Consul; el servicio espera a que estén healthy
docker compose ps                                          # ms-confiabilidad (healthy)
```

**En Kubernetes (kind)**. El sistema completo se levanta desde la raíz con `make cluster && make
desplegar` (llega con el PR de A10). Solo este servicio, en un clúster que ya existe:

```bash
make -C servicios/ms-confiabilidad cluster      # si no hay clúster: kind de un nodo + namespace
make -C servicios/ms-confiabilidad desplegar    # imagen, Secret generado, kind load, kubectl apply -k, rollout status
kubectl -n mercadoandino get deploy,pods,svc,hpa,pdb -l app=ms-confiabilidad
kubectl -n mercadoandino port-forward svc/ms-confiabilidad 8005:80    # /health/ready sin pasar por Traefik
```

## F1 · La imagen

| Etapa | Base | Qué hace |
|---|---|---|
| `build` | `ghcr.io/astral-sh/uv:0.13.7-python3.13-alpine` | `uv sync --frozen --no-dev`. Primero copia `pyproject.toml` y `uv.lock` y después `app/`, así un cambio de código no reinstala las dependencias |
| `base` | `python:3.13-alpine3.23` | `apk upgrade` (la base publicada traía CVE altas), quita pip y crea el usuario `andino` con uid 10001 |
| `runtime` | `scratch` + `COPY --from=base / /` | Aplana el sistema ya parchado en una capa, copia `.venv` y `app/`, `USER 10001`, `HEALTHCHECK` con Python a `/health/live` y `CMD` en forma exec con keep-alive de 65 s |

Resultado medido: **215,5 MB** (215 528 116 bytes), `docker run --rm --entrypoint id mercadoandino/ms-confiabilidad:1.0.0 -u`
→ `10001`, trivy CRITICAL/HIGH con arreglo → 0, `docker history` de 8 capas sin secretos
([imagen.txt](../../docs/evidencias/ms-confiabilidad/p3/imagen.txt)). Por qué Alpine y por qué aplanar:
[ADR-0003](../../docs/adr/0003-imagen-alpine-multietapa.md); por qué 65 s de keep-alive:
[ADR-0017](../../docs/adr/0017-keep-alive-servidor-mayor-que-cliente.md).

En compose, `ms-confiabilidad` tiene `depends_on` con `condition: service_healthy` hacia
`confiabilidad-bd` (`pg_isready`) y Consul: no arranca con la base todavía iniciando
([compose.txt](../../docs/evidencias/ms-confiabilidad/p3/compose.txt)).

## F2 · Kubernetes

| Manifiesto | Qué crea | Lo importante |
|---|---|---|
| [`deployment.yaml`](k8s/deployment.yaml) | Deployment, 3 réplicas | `RollingUpdate` con `maxUnavailable: 0` y `maxSurge: 1`; sonda de arranque y de vida en `/health/live`, de listo en `/health/ready` (la única que toca la base); requests 100m/128Mi, limits 500m/256Mi; uid 10001, `readOnlyRootFilesystem`, sin capacidades; `preStop` de 5 s para no cortar peticiones |
| [`configmap.yaml`](k8s/configmap.yaml) | `ms-confiabilidad-config` | Solo `CONFIABILIDAD_*` sin secretos: entorno, emisor de tokens, OTLP, circuito y mamparo |
| `ms-confiabilidad-secret` | Secret | Lo crea [`scripts/crear_secretos.sh`](scripts/crear_secretos.sh) al desplegar con una clave aleatoria; en el repo solo está [`secret.ejemplo.yaml`](k8s/secret.ejemplo.yaml), sin valores reales |
| [`service.yaml`](k8s/service.yaml) | Service ClusterIP :80 → 8005 | Nadie de afuera lo ve: se entra por Traefik |
| [`bd.yaml`](k8s/bd.yaml) | StatefulSet `confiabilidad-bd` (PostgreSQL 17) | Volumen de 1 Gi: los escenarios sobreviven a que se borre el pod ([ADR-0013](../../docs/adr/0013-base-de-datos-por-servicio.md)) |
| [`hpa.yaml`](k8s/hpa.yaml) | HPA de 3 a 6 réplicas al 70 % de CPU | Bajada estabilizada en 120 s ([ADR-0014](../../docs/adr/0014-hpa-confiabilidad.md)) |
| [`pdb.yaml`](k8s/pdb.yaml) | PodDisruptionBudget `minAvailable: 2` | Un drenado nunca baja de dos réplicas |
| [`networkpolicy.yaml`](k8s/networkpolicy.yaml) | NetworkPolicy de la base | Al puerto 5432 solo entran los pods de ms-confiabilidad. Probado: desde un pod de pedidos la conexión se queda en `TimeoutError` y desde uno de confiabilidad conecta ([red.txt](../../docs/evidencias/ms-confiabilidad/p3/red.txt)) |

Salida real con 20 operadores de Locust activos ([rollout.txt](../../docs/evidencias/ms-confiabilidad/p3/rollout.txt)):

```text
$ kubectl -n mercadoandino get deploy,pods,svc,hpa,pdb -l app=ms-confiabilidad -o wide   (extracto)
deployment.apps/ms-confiabilidad   3/3     3            3           17m   api          mercadoandino/ms-confiabilidad:1.0.0
horizontalpodautoscaler.autoscaling/ms-confiabilidad   Deployment/ms-confiabilidad   cpu: 5%/70%   3   6   3   17m
poddisruptionbudget.policy/ms-confiabilidad   2               N/A               1                     17m

$ kubectl -n mercadoandino rollout restart deploy/ms-confiabilidad
deployment.apps/ms-confiabilidad restarted
$ kubectl -n mercadoandino rollout status deploy/ms-confiabilidad
Waiting for deployment "ms-confiabilidad" rollout to finish: 1 out of 3 new replicas have been updated...
Waiting for deployment "ms-confiabilidad" rollout to finish: 2 out of 3 new replicas have been updated...
Waiting for deployment "ms-confiabilidad" rollout to finish: 1 old replicas are pending termination...
deployment "ms-confiabilidad" successfully rolled out
$ kubectl -n mercadoandino rollout undo deploy/ms-confiabilidad
deployment.apps/ms-confiabilidad rolled back
$ kubectl -n mercadoandino rollout status deploy/ms-confiabilidad
deployment "ms-confiabilidad" successfully rolled out

Locust durante el restart y el undo: 929 peticiones, 0 fallas, p50 8 ms, p95 33 ms, p99 71 ms
```

## F3 · Pruebas

| Archivo | Qué prueba |
|---|---|
| `conftest.py` | **Repositorio falso**: la app real con `tipo_repositorio="memoria"` y un emisor de tokens RSA que nace y muere con la prueba. Sin Keycloak, sin base y sin red |
| `test_integracion_async.py` | **`httpx.AsyncClient`** con `ASGITransport`: el ciclo completo de un escenario y 10 creaciones simultáneas con el mismo nombre: exactamente una 201, las demás 409 (o 503 del mamparo), nunca un 500 |
| `test_contrato_openapi.py` | **Schemathesis** sobre el `openapi.json` del servicio: ningún 5xx, solo códigos documentados, cuerpos con el esquema declarado |
| `test_limites.py` | **Valores límite**: SLO = 100 % (presupuesto 0), MTBF = 0 (422), MTTR = 0, 1 réplica, tope de réplicas, `nan` e `inf`, ids fuera del INTEGER de PostgreSQL |
| `test_propiedades.py` | **Hypothesis**: más réplicas nunca bajan la disponibilidad, agregar un servicio en serie nunca la sube, concurrente nunca tarda más que secuencial |
| `test_circuito.py` | Circuito hacia la base con reloj falso: se abre a los 5 fallos, responde 503 sin esperar y se cierra solo |
| `test_postgres_real.py` | PostgreSQL real con Testcontainers: tres motores escribiendo en la misma base, como las tres réplicas (se salta si no hay Docker) |
| `test_vectores.py`, `test_api.py`, `test_escenarios.py`, `test_seguridad.py`, `test_resiliencia.py`, `test_observabilidad.py`, `test_persistencia.py` | Lo de los parciales 1 y 2: vectores de la ficha, CRUD, 401/403, mamparo, registros y trazas, persistencia |

Todas son deterministas: corren igual en orden fijo y en orden aleatorio (`-p randomly`), Hypothesis
usa `derandomize=True` y el circuito usa un reloj falso en vez de `sleep`.

## F4 · Calidad y CI

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run bandit -q -r app && uv run pip-audit
uv run pytest -q -p no:randomly --cov=app --cov-branch --cov-fail-under=80
uv run pytest -q -p randomly
```

Resultado: cero hallazgos en las cinco herramientas, **147 pruebas** y **95,88 % de cobertura de
ramas** ([calidad.txt](../../docs/evidencias/ms-confiabilidad/p3/calidad.txt)). En la CI
(`.github/workflows/calidad.yml`, de A10) el servicio entra solo a las matrices porque tiene
`k8s/kustomization.yaml`: calidad con esas mismas puertas, imagen con caché de capas, revisión de
uid y tamaño, trivy CRITICAL/HIGH y publicación en `ghcr.io/<dueño>/ms-confiabilidad:<sha>`, nunca
`latest`.

## F5 · Medición en el clúster

**Carga oficial** (Locust dentro de la red de kind, 200 usuarios durante 3 minutos, ensayo desde
cero del 5 de diciembre). Las tres rutas de este servicio:

| Ruta | Peticiones | Fallas | p50 | p95 | p99 | SLO p95 ≤ 300 ms |
|---|---:|---:|---:|---:|---:|---|
| `POST /api/v1/disponibilidad/serie` | 2626 | 0 | 8 ms | 29 ms | 100 ms | cumple |
| `POST /api/v1/escenarios` | 862 | 0 | 14 ms | 59 ms | 150 ms | cumple |
| `GET /api/v1/escenarios/{id}` | 862 | 0 | 10 ms | 33 ms | 120 ms | cumple |

Todo el sistema: 18 323 peticiones, 0 fallas, p95 40 ms. El HPA subió el servicio a 4 réplicas con
la CPU al 74 % y lo volvió a bajar a 3 ([carga.txt](../../docs/evidencias/ms-confiabilidad/p3/carga.txt)).

**Disponibilidad medida frente a la calculada (caos E3).** Con 30 operadores activos se borró una
de las tres réplicas. Kubernetes la repuso en **7 s**, sin reinicios. Locust midió **1701 peticiones
y 0 fallas: 100,0000 %**. Con esos 7 s fuera de 92 s, la disponibilidad media de cada réplica fue
0,974638, y el propio servicio calcula (`POST /api/v1/disponibilidad/paralelo`):

| Réplicas | Calculada por ms-confiabilidad | Minutos al mes fuera (× 43 200) |
|---:|---:|---:|
| 1 | 97,4638 % | 1095,6 (no cumple el SLO 99,5 %) |
| 2 | 99,9357 % | 27,8 |
| 3 | 99,9984 % | 0,7 |
| 6 | 100,0000 % | ≈ 0 |

La fórmula `1 − (1 − A)^n` predice 99,9984 % con 3 réplicas, es decir 0,03 fallas esperadas en 1701
peticiones, y se midieron 0. En E1 (una réplica de pedidos) el servicio calculó 99,9984 % para la
cadena completa con tres réplicas cada uno, y Locust midió 100 % en 1785 peticiones
([caos-e3.md](../../docs/evidencias/ms-confiabilidad/p3/caos-e3.md)).

**La base caída** (verificación 11 de `scripts/e2e-k8s.sh`): las tres réplicas pasan a 0/1 listas en
12 s y **RESTARTS sigue en 0**, porque la sonda de vida no mira la base. Cuando la base vuelve, las
tres quedan listas en 16 s. Mientras tanto, el circuito hacia la base responde 503 al instante en
vez de dejar cada petición esperando 2 s ([ADR-0016](../../docs/adr/0016-circuito-propio-asincrono.md)).

## Cambio en vivo (sustentación)

Cambiar las réplicas y recalcular con el propio servicio. El mínimo lo manda el HPA, así que se cambia
ahí; si solo se escalara el Deployment, el HPA lo devolvería a 3:

```bash
kubectl -n mercadoandino patch hpa ms-confiabilidad --type merge -p '{"spec":{"minReplicas":4}}'
kubectl -n mercadoandino get hpa/ms-confiabilidad deploy/ms-confiabilidad   # 4/4 en unos segundos
TOKEN=$(bash scripts/token.sh operador)                                     # script de la raíz (A10)
curl -s -X POST http://127.0.0.1:8080/api/v1/disponibilidad/paralelo -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"disponibilidad":0.974638,"replicas":4}'
# El mismo cambio en un escenario guardado (recalcula al leer):
curl -s -X PATCH http://127.0.0.1:8080/api/v1/escenarios/<id> -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"replicas":{"ms-confiabilidad":4}}'
kubectl -n mercadoandino patch hpa ms-confiabilidad --type merge -p '{"spec":{"minReplicas":3}}'   # se deja como estaba
```

Ensayado así ([vivo.txt](../../docs/evidencias/ms-confiabilidad/p3/vivo.txt)): con el mínimo del HPA en 4, el Deployment quedó 4/4 a los 14 s y el servicio pasó de 99,9984 % (0,70 min al mes fuera) a 99,99996 % (0,018 min). En un escenario guardado, el PATCH de `replicas` llevó la indisponibilidad de 1095,6 min con una réplica a 27,8, 0,70 y 0,018 min con dos, tres y cuatro. Después se borró el pod de la base y el escenario se volvió a leer igual, con RESTARTS en 0 (persistencia del StatefulSet).

## Preguntas de la sustentación

1. **¿Qué disponibilidad predice y qué midió?** Para 3 réplicas que fallan como en E3, el servicio
   predice 99,9984 %, y Locust midió 100 % (1701 de 1701). Las dos cifras coinciden porque con esa
   predicción se esperaban 0,03 fallas. Lo que la fórmula no ve son las peticiones que estaban dentro
   del pod borrado; el `preStop` de 5 s y `maxUnavailable: 0` hacen que sean cero.
2. **¿Presupuesto de error frente a réplicas en kind?** El SLO de 99,5 % deja 216 min al mes. Con la A
   medida en E3, una réplica gastaría 1095,6 min, cinco veces el presupuesto; dos gastarían 27,8 y
   tres 0,7. En el papel, de dos réplicas para arriba ya se cumple. Pero en kind las tres réplicas
   están en **un solo nodo** y usan **una sola base**, y esas fallas no son independientes: si cae el
   nodo o la base, caen todas. La fórmula supone fallas independientes, así que seis réplicas no
   compran presupuesto contra eso. Las réplicas de más que agrega el HPA son para la latencia, no
   para la disponibilidad. Lo que sí compraría presupuesto es un segundo nodo con
   `topologySpreadConstraints` y una réplica de la base (deudas D11 y D6 en `docs/PRODUCCION.md`).
3. **¿Qué caso límite estuvo cerca de pasar sin prueba?** `GET /api/v1/disponibilidad/mttr?mttr_horas=nan`.
   FastAPI acepta `nan` como float, la fórmula devuelve `nan` y el JSON de respuesta no se puede
   armar, así que salía un **500**. Ninguna prueba escrita a mano lo tenía; lo encontró Schemathesis,
   junto con enteros gigantes (500 por desbordamiento), booleanos aceptados como números y ids más
   grandes que el INTEGER de PostgreSQL. Desde el commit `ad4301c` todos responden 422, y
   `test_limites.py` deja fijo cada caso.

De los parciales anteriores siguen valiendo dos respuestas. El DELETE es físico aquí y lógico en
catálogo porque un escenario es un cálculo reproducible y un producto es historia de negocio. Y con
cinco servicios al 99,9 %, dos réplicas de pagos bajan la indisponibilidad de ≈215,57 a ≈172,58
min/mes.

## Contrato

| Método | Ruta | Éxito | Errores | Ámbito |
|---|---|---|---|---|
| POST | `/api/v1/escenarios` | 201 + `Location` + resultado | 409, 422, 503 | `confiabilidad:escribir` |
| GET | `/api/v1/escenarios?limite=&desplazamiento=` | 200 + `X-Total-Count` | 422 | `confiabilidad:leer` |
| GET | `/api/v1/escenarios/{id}` | 200 | 404, 422 | `confiabilidad:leer` |
| PUT | `/api/v1/escenarios/{id}` | 200 (recalcula) | 404, 409, 422, 503 | `confiabilidad:escribir` |
| PATCH | `/api/v1/escenarios/{id}` (`slo` y/o `replicas`) | 200 (recalcula) | 404, 422, 503 | `confiabilidad:escribir` |
| DELETE | `/api/v1/escenarios/{id}` | 204 (borrado físico) | 404 | `confiabilidad:escribir` |
| POST/GET | `/api/v1/disponibilidad/…`, `/mtbf/serie`, `/presupuesto-error`, `/latencia/…` | 200 | 422 | `confiabilidad:leer` |
| GET | `/health`, `/health/live`, `/health/ready`, `/diagnostico`, `/metrics` | 200 (`ready` da 503 si la base no responde) | — | público |

Sin `Authorization` o con un token malo (firma, `exp`, `aud`, `iss`, HS256, `alg=none`) responde
**401** con `WWW-Authenticate: Bearer`; sin el ámbito, **403**. El algoritmo está fijo en `RS256`
en el código y el `sub` del token queda en `creado_por`.

## Persistencia y resiliencia

- **Persistencia.** En Kubernetes y en compose: PostgreSQL propio
  ([ADR-0013](../../docs/adr/0013-base-de-datos-por-servicio.md)), con la URL en el Secret. En local:
  SQLite (`./data/confiabilidad.db`). En las pruebas: memoria. Lo único que cambia es la fábrica
  `crear_repositorio`.
- **Circuito hacia la base.** Si la base falla 5 veces seguidas, el circuito se abre: responde 503 al
  instante y a los 10 s prueba otra vez. Es propio y no pybreaker, porque pybreaker guarda el candado
  mientras corre la consulta y pone todas las peticiones en fila
  ([ADR-0016](../../docs/adr/0016-circuito-propio-asincrono.md)).
- **Mamparo.** Admite 20 escrituras simultáneas; con el cupo lleno responde 503 con `Retry-After: 1`
  y las lecturas no se afectan.
- **Sondas.** La de vida solo dice «el proceso responde». La de listo toca la base, con un plazo de
  conexión de 2 s, menor que los 3 s de la sonda.

## Observabilidad

| Señal | Qué emite | Dónde verla |
|---|---|---|
| Registros | JSON con `servicio`, `request_id`, `trace_id` y `span_id`; los datos prohibidos van censurados | `kubectl -n mercadoandino logs deploy/ms-confiabilidad` |
| Trazas | Tramo manual `confiabilidad.calcular` dentro de la traza del llamador (`traceparent`) | Collector → Tempo |
| Métricas | `confiabilidad_escenarios_calculados_total`, `confiabilidad_calculo_duracion_segundos`, `confiabilidad_escenarios_guardados` | `/metrics` |

SLI de disponibilidad: peticiones sin 5xx sobre el total. SLO: 99,5 % en 30 días, es decir 216
minutos de presupuesto. SLI de latencia: p95 de las lecturas menor que 300 ms. Los SLO de los seis
servicios están en [`docs/DISPONIBILIDAD.md`](../../docs/DISPONIBILIDAD.md) §7.

## Configuración

Un valor inválido impide el arranque, y `SEGURIDAD_ACTIVA=false` solo se acepta en `local` y `test`.

| Variable (`CONFIABILIDAD_…`) | Defecto | En Kubernetes |
|---|---|---|
| `ENTORNO` | `local` | `dev` |
| `NIVEL_LOG` / `DOCS_HABILITADA` | `INFO` / `true` | `INFO` / `false` |
| `TIPO_REPOSITORIO` | `sql` | `sql` |
| `URL_BD` | `sqlite:///./data/confiabilidad.db` | PostgreSQL, desde el Secret |
| `BD_TIMEOUT_CONEXION` | `2` s | `2` s (menor que el plazo de la sonda) |
| `BREAKER_FALLOS` / `BREAKER_RESET_SEGUNDOS` | `5` / `30` | `5` / `10` |
| `MAMPARO_MAX_CONCURRENTES` | `20` | `20` |
| `JWKS_URL`, `EMISOR`, `AUDIENCIA` | los del realm local | los de `keycloak:8090` |
| `OTLP_ENDPOINT` | `http://localhost:4317` | `http://otel-collector:4317` |
| `CONSUL_URL` | vacío (no se registra) | vacío: en Kubernetes descubre el DNS |
| `MINUTOS_MES_DEFECTO`, `DECIMALES_PORCENTAJE`, `PAGINA_TAMANO_MAXIMO` | `43200`, `4`, `100` | igual |

## Decisiones (ADR)

| ADR | Decisión |
|---|---|
| [0003](../../docs/adr/0003-imagen-alpine-multietapa.md) | Imagen multietapa sobre Alpine, uid 10001, base parchada y aplanada |
| [0013](../../docs/adr/0013-base-de-datos-por-servicio.md) | Base PostgreSQL propia en un StatefulSet |
| [0014](../../docs/adr/0014-hpa-confiabilidad.md) | HPA de 3 a 6 al 70 % de la CPU |
| [0016](../../docs/adr/0016-circuito-propio-asincrono.md) | Circuito propio hacia la base en vez de pybreaker |
| [0017](../../docs/adr/0017-keep-alive-servidor-mayor-que-cliente.md) | Keep-alive del servidor (65 s) mayor que el de quien llama |

## Evidencias

- Parcial 3: [`docs/evidencias/ms-confiabilidad/p3/`](../../docs/evidencias/ms-confiabilidad/p3/) con
  `imagen.txt`, `compose.txt`, `rollout.txt`, `vivo.txt`, `red.txt`, `calidad.txt`, `carga.txt` y
  `caos-e3.md`.
- Parcial 2: [`docs/evidencias/ms-confiabilidad/`](../../docs/evidencias/ms-confiabilidad/) con
  `curl.txt`, `persistencia.txt`, `traza.txt`, `logs.txt` y `pytest.txt`.
