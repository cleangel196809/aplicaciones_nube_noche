# Matriz de trazabilidad v3 · requisito → servicio → prueba

**Regla del Proyecto final:** ningún requisito del cliente sin una prueba que lo respalde. Cada fila nombra la prueba **ejecutable** (archivo y función, o verificación de `scripts/e2e-k8s.sh`) y dónde está hoy.

Leyenda de la columna «Estado de la prueba»: ✅ existe y pasa en el repositorio · 🔵 existe en un PR abierto de su dueño · 🟡 definida en la ficha o en `e2e-k8s.sh`, pendiente de su dueño · ❌ sin prueba.

Los archivos `evidencias/NN-*.txt` están en `servicios/ms-pagos/evidencias/` (salidas reales del flujo de CI en kind).

Revisado el 6 de diciembre de 2026 contra `main` (sin integraciones desde el 10 de noviembre), los PR #7 a #14 y las ramas `feat/p3-*`.

## 1. Requisitos del cliente

R1 a R5 vienen del enunciado del Corte 1; R6 y R7 del Parcial 2; R8 a R12 de la condición de operaciones del Proyecto final («artefacto autocontenido, reproducible, tres réplicas, que reemplace sola una réplica que muera, que se actualice sin cortar el tráfico y que venga con evidencia»).

| # | Requisito del cliente | Servicio(s) | Prueba que lo respalda | Estado |
|---|---|---|---|---|
| R1 | Catálogo filtrado por categoría con disponibilidad real | ms-catalogo, ms-inventario, bff-web | `servicios/ms-catalogo/tests/test_catalogo.py` (filtro); degradación `disponible=null` en la ficha A05 F3 | ✅ catálogo · 🟡 BFF (A05) |
| R2 | **No vender lo que no se tiene** | ms-inventario, ms-pagos | `tests/aceptacion/test_s1_inventario.py::test_reserva_excesiva_409`; `servicios/ms-pagos/tests/test_p3_integracion_async.py::test_409_por_stock_insuficiente_con_contenido` (409 con `sku`, `solicitado`, `disponible`) | ✅ |
| R3 | Compra en un solo paso desde la app | bff-web → ms-pedidos → ms-pagos | Verificación 5 de `e2e-k8s.sh` (201 CONFIRMADO por el perímetro); tramo de pagos: `test_p3_integracion_async.py::test_autorizar_201_y_consultar_200` | ✅ pagos · 🟡 recorrido completo (A04, A12) |
| R3.1 | **Nunca cobrar dos veces** (reintento, rollout o cambio de pod) | ms-pagos | `tests/aceptacion/test_s3_pagos.py::test_reintento_con_la_misma_idempotency_key_no_cobra_dos_veces`; `servicios/ms-pagos/tests/test_p3_idempotencia_replicas.py::test_dos_pods_con_la_misma_clave_cobran_una_sola_vez` (también con PostgreSQL real en CI) | ✅ |
| R4 | Escalar horizontalmente sin editar direcciones | todos | Verificación 4 de `e2e-k8s.sh` (DNS interno); `evidencias/02-despliegue.txt` de ms-pagos (un pod resuelve `ms-pagos`, `ms-inventario`, `pagos-db` por nombre); `tests/aceptacion/test_s4_replicas.py` (Compose + Consul) | ✅ ms-pagos · 🟡 sistema (A08) |
| R5 | Demostrar con números la disponibilidad que percibe el cliente | ms-confiabilidad | `servicios/ms-confiabilidad/tests/test_vectores.py`; [`../SLO.md`](../SLO.md) §3 (cadena 99,45 %) y §6 (medición) | ✅ |
| R6 | Solo quien tiene el permiso opera (401/403) | todos | `servicios/ms-pagos/tests/test_seguridad_p2.py` (6 tokens inválidos → 401; sin ámbito → 403); Schemathesis con seguridad encendida (`test_p3_contrato_schemathesis.py`); verificación 6 de `e2e-k8s.sh`; `evidencias/03-seguridad.txt` (401/403/201 dentro del clúster) | ✅ pagos · 🟡 perímetro (A09) |
| R7 | Saber qué pasa en producción (trazas, métricas, SLO) | todos | `servicios/ms-pagos/tests/test_observabilidad_p2.py`; `evidencias/06-sli-metricas.txt`; verificación 12 de `e2e-k8s.sh` (traza de 3 servicios en Tempo) | ✅ pagos · 🟡 Tempo (A12) |
| R8 | Artefacto reproducible: corre igual en cualquier máquina | todos | CI «Construir, escanear y publicar»: imagen < 250 MB, `id -u` = 10001, trivy; verificaciones 1 y 3 de `e2e-k8s.sh` | ✅ ms-pagos · 🟡 resto |
| R9 | Tres réplicas que se reemplazan solas | todos | Verificaciones 2 y 9 de `e2e-k8s.sh`; `evidencias/05-caos.txt` (pod borrado con carga, 3/3 de nuevo sin 5xx) | ✅ ms-pagos · 🟡 resto |
| R10 | Actualizar sin cortar el tráfico, y poder volver atrás | todos | Verificaciones 7 y 8 de `e2e-k8s.sh`; `evidencias/04-rollout-undo.txt` (set image + rollout undo con Locust: 5xx contados) | ✅ ms-pagos · 🟡 resto |
| R11 | Una dependencia caída no tumba la compra (respuesta < 1 s) | ms-pedidos, ms-pagos | `servicios/ms-pagos/tests/test_resiliencia_p2.py` (circuito abierto, 503 + `Retry-After`); `evidencias/07-circuito.txt` (inventario en 0 réplicas, 503 en ms, recuperación a 201); verificación 10 de `e2e-k8s.sh` | ✅ pagos · 🟡 pedidos (A04) |
| R12 | Un cambio que rompe el contrato no llega a producción | todos | `servicios/ms-pagos/tests/test_p3_contrato_schemathesis.py` en cada PR (job «Calidad y pruebas»); Pact pedidos-inventario (A10) | ✅ pagos · 🟡 Pact (A10) |

**Sin prueba (❌):** ninguno. Las filas 🟡 tienen la prueba definida (ficha o `e2e-k8s.sh`) pero dependen de que su dueño la integre.

## 2. Requisito más débil y qué haría

**R3 (compra en un solo paso)**: es el requisito que genera ingresos y su única prueba de extremo a extremo (verificación 5 de `e2e-k8s.sh`) depende de cuatro acciones (A04, A05, A09, A12) que al 6 de diciembre no están en `main`. Lo que sí está probado es cada tramo por separado (pagos con contrato, integración e idempotencia entre réplicas). Acción: mientras llega el E2E, un **contrato consumidor-productor** entre ms-pedidos y ms-pagos (el formato de `total` y el `409` con contenido, divergencia D5 del Corte 1) protege la frontera más frágil sin levantar el sistema entero.

## 3. Doce factores en Kubernetes (actualiza la sección 2 de `trazabilidad.md`)

| Factor | Evidencia v3 | Estado |
|---|---|---|
| III · Configuración | `ConfigMap` `ms-pagos-config` + `Secret` `ms-pagos-secret` con `envFrom`; la misma imagen en todos los entornos | ✅ |
| IV · Servicios de respaldo | `PAGOS_URL_BD` en el Secret apunta a `pagos-db` (PostgreSQL); cambiarla no toca el código | ✅ |
| V · Construir, liberar, ejecutar | CI construye una vez, etiqueta por SHA y la misma imagen se despliega | ✅ |
| VI · Procesos sin estado | **Cerrado en v3:** las 3 réplicas guardan pagos y claves de idempotencia en PostgreSQL (en el Corte 1 era memoria del proceso, ⚠️) | ✅ |
| IX · Desechabilidad | `preStop` 5 s + `PAGOS_APAGADO_SEGUNDOS=20` < 30 s de gracia; `CMD` exec | ✅ |
| XI · Registros | JSON por salida estándar, recolectados por el clúster (Loki, A12) | ✅ |
