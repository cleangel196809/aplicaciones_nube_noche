# Lista de verificación de producción · MercadoAndino v3

Cada casilla dice CÓMO se comprueba y dónde está la evidencia. Las salidas completas del ensayo
desde cero del 5 de diciembre de 2026 están en [`docs/evidencias/p3/`](evidencias/p3/). Una casilla
sin marcar es deuda técnica reconocida: está abajo, con su riesgo y lo que haría falta.

## Imagen y contenedor

| | Requisito | Cómo se comprueba | Evidencia |
|---|---|---|---|
| ☑ | Versión fija en toda imagen, nunca `latest` | etapa «reglas» de la tubería; `grep image:` en los manifiestos | [ADR-0010](adr/0010-etiquetas-por-sha-nunca-latest.md) |
| ☑ | Menos de 250 MB | `docker image ls`; verificación 3 | ms-confiabilidad 215,5 MB, simuladores 182,5 MB ([imagenes.txt](evidencias/p3/imagenes.txt)) |
| ☑ | Corre con uid 10001, nunca root | `docker run --rm IMG id -u` → 10001; verificación 3 | [imagenes.txt](evidencias/p3/imagenes.txt) |
| ☑ | Sin secretos en ninguna capa | `docker history`; verificador del docente | [imagenes.txt](evidencias/p3/imagenes.txt), [ADR-0009](adr/0009-secretos-generados-al-desplegar.md) |
| ☑ | `CMD` en forma exec y `HEALTHCHECK` que no toca dependencias | Dockerfiles | [ADR-0003](adr/0003-imagen-alpine-multietapa.md) |
| ☑ | Sin CVE críticas ni altas con arreglo | trivy en la etapa «imágenes» | 0 en las siete imágenes ([imagenes.txt](evidencias/p3/imagenes.txt)) |

## Kubernetes

| | Requisito | Cómo se comprueba | Evidencia |
|---|---|---|---|
| ☑ | Despliegue de cero con dos comandos | `make cluster && make desplegar` en un clúster limpio | [ensayo.txt](evidencias/p3/ensayo.txt) |
| ☑ | Tres réplicas listas por microservicio | `kubectl get deploy`; verificación 2 | [e2e.txt](evidencias/p3/e2e.txt) |
| ☑ | requests y limits en todos los contenedores | manifiestos (100m/128Mi – 500m/256Mi) | `tests/simuladores/sistema/k8s/`, `servicios/ms-confiabilidad/k8s/` |
| ☑ | Tres sondas; liveness nunca mira dependencias | verificación 11: base caída → NotReady sin reinicios | [ADR-0008](adr/0008-sondas-sin-dependencias-ajenas.md), [e2e.txt](evidencias/p3/e2e.txt) |
| ☑ | Actualización progresiva sin 5xx y reversión | verificaciones 7 y 8 con carga activa; `rollout restart` y `rollout undo` de ms-confiabilidad con 20 operadores (929 peticiones, 0 fallas) | [e2e.txt](evidencias/p3/e2e.txt), [rollout.txt](evidencias/ms-confiabilidad/p3/rollout.txt) |
| ☑ | PodDisruptionBudget (mínimo 2 disponibles) | `kubectl get pdb` | [ensayo.txt](evidencias/p3/ensayo.txt) |
| ☑ | Autoescalado de ms-confiabilidad (3 a 6) | `kubectl get hpa` después de la carga: subió a 4 con la CPU al 74 % y volvió a 3 | [carga.txt](evidencias/p3/carga.txt), [ADR-0014](adr/0014-hpa-confiabilidad.md) |
| ☑ | Los datos sobreviven al pod de la base | borrar `confiabilidad-bd-0` y volver a leer el escenario | [vivo.txt](evidencias/ms-confiabilidad/p3/vivo.txt) |
| ☑ | Pods sin privilegios (Pod Security `restricted`) | etiqueta del namespace; un pod como root se rechaza al crearse | [amenazas.txt](evidencias/p3/amenazas.txt), [modelo de amenazas](arquitectura/c4-despliegue-y-amenazas.md#4-modelo-de-amenazas-del-contenedor-y-de-kubernetes) |
| ☑ | Secretos generados al desplegar, uno por servicio | `scripts/crear_secretos.sh` | [ADR-0009](adr/0009-secretos-generados-al-desplegar.md) |
| ☐ | NetworkPolicy para TODOS los servicios | solo la base de ms-confiabilidad la tiene, y funciona: otro pod no conecta ([amenazas.txt](evidencias/p3/amenazas.txt)) | deuda D5 |

## Pruebas y calidad

| | Requisito | Cómo se comprueba | Evidencia |
|---|---|---|---|
| ☑ | Cobertura de ramas ≥ 80 % por proyecto | `pytest --cov-branch --cov-fail-under=80` | ms-confiabilidad 95,88 %, simuladores 98,90 % ([calidad.txt](evidencias/p3/calidad.txt)) |
| ☑ | ruff, mypy, bandit y pip-audit sin hallazgos | etapa «calidad» | [calidad.txt](evidencias/p3/calidad.txt) |
| ☑ | Mismo resultado en orden fijo y aleatorio | `-p no:randomly` y `-p randomly` | [calidad.txt](evidencias/p3/calidad.txt), [ADR-0012](adr/0012-tuberia-con-puertas-y-pruebas-intermitentes.md) |
| ☑ | Schemathesis sobre los seis openapi.json | etapa «contrato» | [contrato.txt](evidencias/p3/contrato.txt) |
| ☑ | Contrato Pact pedidos → inventario; romperlo hace fallar el flujo | paso «Romper el contrato a propósito» | [contrato.txt](evidencias/p3/contrato.txt), [ADR-0011](adr/0011-contrato-frente-a-extremo-a-extremo.md) |

## Operación

| | Requisito | Cómo se comprueba | Evidencia |
|---|---|---|---|
| ☑ | p50, p95 y p99 de Locust frente al SLO (p95 ≤ 300 ms, 99,5 %) | `make carga` (200 usuarios, 3 minutos) | [carga.txt](evidencias/p3/carga.txt) |
| ☑ | Experimentos de caos con hipótesis, inyección, observación y conclusión | `make caos` | [caos.md](evidencias/p3/caos.md) |
| ☑ | Circuitos que abren y fallan rápido | caos E2 y verificación 10: 503 en milisegundos | [ADR-0019](adr/0019-circuito-del-bff-hacia-inventario.md) |
| ☑ | Una traza con tres o más servicios | verificación 12 (Tempo) | [e2e.txt](evidencias/p3/e2e.txt) |
| ☑ | Registros JSON con `request_id` y `trace_id`, sin datos prohibidos | `tests/observabilidad/` | [tests/README.md](../tests/README.md) |
| ☐ | Alertas cuando se gasta el presupuesto de error | no hay Prometheus ni Alertmanager | deuda D4 |
| ☐ | Copias de seguridad de la base | no hay | deuda D6 |

## Entrega continua

| | Requisito | Cómo se comprueba | Evidencia |
|---|---|---|---|
| ☑ | Tubería con puertas que detienen el despliegue | `.github/workflows/calidad.yml` | [TUBERIA.md](TUBERIA.md) |
| ☑ | Imágenes construidas una vez, escaneadas y publicadas por SHA | etapa «imágenes» | `ghcr.io/carlithoswilches/<servicio>:<sha>` |
| ☑ | E2E en kind dentro de la CI, con informes como artefactos | etapa «kind» | artefacto `informes-carga-caos-e2e` |
| ☐ | Todo cambio revisado por un compañero antes de fusionar | Pull Request con revisión cruzada | se pide al abrir el PR |

## Deuda técnica reconocida

| # | Deuda | Riesgo | Qué haría falta | Prioridad |
|---|---|---|---|---|
| D1 | Cinco de los seis servicios (y Keycloak) son **simuladores**: los reales de A01 a A05 aún no traen `k8s/` | Lo medido es el sistema con simuladores; los reales pueden comportarse distinto | Cada compañero agrega `servicios/<svc>/k8s/kustomization.yaml`: el Makefile lo toma solo y el mismo Pact y las mismas 12 verificaciones corren contra él | alta |
| D2 | Sin límite de tasa en el perímetro | Un cliente con token puede saturar el sistema | Política de A09 (o middleware de Traefik) y prueba con Locust esperando 429 | alta |
| D3 | El rol de Traefik puede leer Secrets de todo el clúster | Si Traefik se compromete, lee todos los secretos | Role + RoleBinding en el namespace y sin `secrets` mientras no haya TLS | alta |
| D4 | Sin alertas sobre el SLO | Se gasta el presupuesto de error sin que nadie se entere | Prometheus + alertas de quema de presupuesto (multi-ventana) | media |
| D5 | NetworkPolicy solo en la base de ms-confiabilidad | Movimiento lateral entre pods del namespace | Política de «negar todo» y permitir solo los caminos del diagrama de contenedores | media |
| D6 | Sin copias de seguridad de PostgreSQL | Perder el volumen es perder los escenarios guardados | CronJob con `pg_dump` a un almacenamiento aparte, y probar la restauración | media |
| D7 | Imágenes sin firma y desplegadas por etiqueta, no por digest | No se puede probar que lo que corre es lo que se escaneó | cosign en la CI y despliegue por `@sha256:` | media |
| D8 | Tiempo de conexión de 2 s entre servicios (CONVENCIONES §8) | En los primeros segundos de una caída cada réplica paga 2 s hasta que abre el circuito (caos E2) | Proponer al grupo 0,5 s para conexiones dentro del clúster | baja |
| D9 | Sin TLS en el perímetro ni entre servicios | Tráfico en claro si el clúster deja de ser local | Certificado en Traefik; mTLS con un mesh | baja en kind, alta fuera |
| D10 | Acciones de GitHub fijadas por etiqueta y no por SHA | Una etiqueta movida cambia el código que corre en la CI | Fijarlas por SHA y actualizarlas con Dependabot | baja |
| D11 | Un solo nodo | No se prueba la caída de un nodo ni la dispersión entre nodos | `topologySpreadConstraints` y un clúster de varios nodos | baja ([ADR-0002](adr/0002-kind-un-nodo.md)) |
