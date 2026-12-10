# A12 · Integración de MercadoAndino v3

Juan Camilo Malpica Silva · P4

La ejecución en kind requiere que la rama de A01 ya esté incorporada al checkout. Los manifiestos de observabilidad y las verificaciones de A12 viven en un PR separado.

## Clúster de pruebas

Ejecuta los experimentos en un clúster kind dedicado. Las verificaciones eliminan un pod de catálogo y escalan temporalmente su base a cero. La suite completa también actualiza y revierte el catálogo y detiene el inventario mientras comprueba el circuito de pedidos.

```bash
make cluster
make desplegar
kubectl --context kind-andino apply -k k8s/observabilidad
kubectl --context kind-andino -n mercadoandino rollout status deployment/cliente-e2e
kubectl --context kind-andino -n mercadoandino rollout status daemonset/otel-collector
kubectl --context kind-andino -n mercadoandino rollout status deployment/prometheus
bash scripts/e2e-k8s.sh --catalogo
```

`--catalogo` comprueba el arranque, las tres réplicas, el tamaño de la imagen y UID, el contrato público, el reemplazo bajo tráfico, la caída de la base sin reinicios, el descubrimiento de las tres réplicas en Prometheus y la correlación del mismo Trace ID en Tempo y Loki. Usa un cliente independiente dentro del clúster para mantener el tráfico dirigido al Service mientras cambia uno de sus pods. El reporte de reemplazo incluye peticiones, errores, p95 y tiempo hasta recuperar las tres réplicas. Se puede ampliar la ventana con `E2E_CARGA_SEGUNDOS=60`.

## Recorridos completos

`bash scripts/e2e-k8s.sh --completo` verifica los doce puntos del enunciado y devuelve código 1 cuando falla alguno. Requiere las configuraciones de Traefik y Keycloak y los demás microservicios del equipo. Las pruebas de compra y cancelación usan una clave de idempotencia nueva, el SKU existente `CAF-001` y validan el estado devuelto por el servicio. La autenticación usa un token de `ana.cliente` en `E2E_TOKEN_CLIENTE` o lo obtiene con `PASS_CLIENTE` desde el cliente de prueba de Keycloak. Proporciona estas variables fuera del repositorio.

| N.º | Evidencia verificada |
|---|---|
| 01 | Nodo kind listo y namespace presente después de `make cluster && make desplegar`. |
| 02–04 | Tres réplicas por microservicio, imágenes locales inferiores a 250 MB con UID 10001 y resolución interna de inventario. |
| 05–06 | Compra 201 CONFIRMADO, cancelación 200 CANCELADO y respuestas 401 con `WWW-Authenticate` y 403 por el perímetro. |
| 07–08 | Actualización y reversión con tráfico activo. Carga en kind una segunda etiqueta de catálogo y proporciona su nombre en `E2E_ROLLOUT_IMAGE`. |
| 09–11 | Reemplazo con tráfico exitoso, circuito de pedidos al interrumpir inventario y NotReady de catálogo con la base caída sin reinicios. |
| 12 | Traza de compra con tres servicios en Tempo y carga de lectura del catálogo con p95 ≤ 300 ms y cero fallos en el `*_stats.csv` indicado en `E2E_LOCUST_CSV`. |

Para la carga, el flujo nocturno crea un Service NodePort temporal en la red Docker de kind que dirige las peticiones a las réplicas listas del catálogo. Ejecuta Locust con 35 usuarios durante 45 segundos y guarda el CSV y la salida del escenario. La traza corresponde a la compra y el percentil al listado y detalle del catálogo.

Si los nombres de los servicios de plataforma difieren, ajusta `E2E_PERIMETRO`, `E2E_KEYCLOAK`, `E2E_PEDIDOS`, `E2E_TEMPO` o `E2E_LOKI` con nombres alcanzables desde el clúster. El contexto se puede especificar con `E2E_CONTEXT` o `KUBE_CONTEXT`. Si no se define, se usa `kind-andino`. Para ejecutables fuera de PATH, usa `E2E_PYTHON`, `E2E_KUBECTL` y `E2E_DOCKER`.

## Observabilidad

OpenTelemetry Collector recibe trazas por gRPC en `otel-collector:4317` y por HTTP en `otel-collector:4318`. Envía las trazas a Tempo y los registros a Loki. En kind el receptor de archivos solo lee los registros de los pods de las aplicaciones del namespace del curso. El DaemonSet monta el directorio de registros del nodo en solo lectura y el recolector usa UID 0 con permisos de lectura de esos archivos. Prometheus consulta `/metrics` en los pods listos con etiqueta `app` y puerto `http`. Grafana carga las tres fuentes y un tablero de métricas y registros del catálogo.

```bash
kubectl --context kind-andino -n mercadoandino port-forward svc/grafana 3000:3000
```

Abre Grafana en `http://localhost:3000`. Las señales del laboratorio usan almacenamiento efímero. Guarda la salida o captura antes de desmontar el clúster.

## Compose para el alcance disponible

El Compose integra catálogo, PostgreSQL y el registro en Consul. El perfil `observabilidad` añade Collector, Tempo, Loki, Prometheus y Grafana. El perfil `equipo` pone en marcha las versiones de pagos y confiabilidad presentes en la rama oficial. Para completar la compra se requieren además inventario, pedidos, BFF, el realm de Keycloak y las rutas de Traefik.

Define `CATALOGO_DB_PASSWORD` y `CATALOGO_URL_BD` de forma local y con la misma contraseña. La URL sigue el patrón `postgresql+psycopg://catalogo:CONTRASENA@catalogo-db:5432/catalogo`. Codifica los caracteres reservados de la contraseña para usarla en la URL. Si vas a probar escrituras, configura también `CATALOGO_EMISOR` y `CATALOGO_JWKS_URL` para tu instancia de Keycloak.

```bash
export CATALOGO_OTLP_ENDPOINT=http://otel-collector:4317
docker compose --profile observabilidad up --build -d
docker compose --profile observabilidad ps
docker compose logs ms-catalogo
```

En Compose, Loki recibe registros enviados por OTLP. Los registros de stdout del catálogo se consultan con `docker compose logs`. En kind el Collector puede leerlos directamente desde los archivos del runtime.

## Aportaciones necesarias para ejecutar las doce verificaciones

| Acción | Qué debe aportar la rama del equipo |
|---|---|
| A02 y A08 | Imagen y manifiestos de inventario, realm Keycloak del curso con cliente de pruebas, usuarios y ámbitos, y configuración de descubrimiento. |
| A04 y A07 | Imagen y manifiestos de pedidos con compra, cancelación y circuito de inventario, junto con la configuración versionada necesaria para reproducirlo. |
| A03 y A06 | Imágenes de pagos y confiabilidad con UID 10001, manifiestos de tres réplicas y señales requeridas. Los contenedores de las versiones anteriores sirven de base en Compose. |
| A05 y A09 | Imagen y manifiestos de BFF y reglas reales de Traefik que conserven autenticación, rutas y propagación de la traza. |

El PR de pedidos y los PR de CI y confiabilidad están abiertos en el repositorio del curso. Para ocuparlos como base de pruebas, importa sus aportes por el flujo de revisión del equipo y apunta `GRUPO_KUSTOMIZE` a los manifiestos integrados. La prueba de autenticación usa los tokens de Keycloak del laboratorio.

## Bitácora por ejecución

| Dato | Registro |
|---|---|
| Fecha, commit, contexto y versión de Kubernetes | Pendiente de ejecución en kind |
| Hipótesis y alcance | Con tres réplicas listas, el Service mantiene las lecturas mientras se reemplaza un pod. |
| Inyección y recuperación | Identificador del pod, hora inicial, hora con 3/3, tiempo de recuperación, peticiones y errores. |
| Locust | Duración, usuarios, p50, p95, p99 y comparación con p95 ≤ 300 ms. |
| Señales relevantes | Trace ID en Tempo, servicios involucrados, registros y métricas de la misma ventana. |
| Incidencia y resolución | Síntoma, causa comprobada, corrección y salida de la repetición. |

Este checkout dispone del catálogo y la infraestructura de observabilidad. La suite completa deja visibles como fallos los recorridos que dependen de servicios o credenciales sin integrar.

### Registro del Parcial 1

La bitácora original registró un arranque por Docker Compose con pruebas de contrato y salud. La sincronización de puertos entre réplicas se resolvió mediante `PUERTO_SERVICIO` y `HOST_ANUNCIADO`. Esta incidencia pertenece al primer corte.
