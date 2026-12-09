# Objetivos de servicio (SLI / SLO) · MercadoAndino v2

Autor: Andrés Camilo Cortés Vela (A11). Los SLO son los que propone A06 en `docs/DISPONIBILIDAD.md` v2 (sección 7, PR #7); este documento los adopta tal cual, agrega los SLI medibles, las consultas y las alertas. Ventana: **30 días** = 43 200 minutos.

## 1. Fórmula del presupuesto de error

```latex
\text{presupuesto (min)} = (1 - \text{SLO}) \times 43\,200
```

Ejemplo para ms-pagos, SLO 99,8 %: (1 − 0,998) × 43 200 = 0,002 × 43 200 = **86,4 minutos al mes**. Es decir, ms-pagos puede fallar 86,4 minutos en 30 días sin incumplir su objetivo.

| SLO | Presupuesto en 30 días |
|---|---|
| 99,95 % | 21,6 min |
| 99,9 % | 43,2 min |
| 99,8 % | 86,4 min |
| 99,5 % | 216,0 min |

## 2. SLI y SLO por servicio

SLI de disponibilidad, igual para todos: **peticiones que no terminan en 5xx / peticiones totales**. Un 4xx es una respuesta correcta del negocio (402, 404, 409) o del permiso (401, 403), así que **no** consume presupuesto. Un 503 por circuito abierto **sí**: el cliente no pudo hacer lo que quería.

| Servicio | SLI de disponibilidad | SLO (30 días) | Presupuesto (min) | SLI de latencia | Alerta |
|---|---|---|---|---|---|
| bff-web | respuestas no-5xx de `/bff/v1/*` / total | 99,9 % | 43,2 | p95 < 500 ms | Consumo del 50 % del presupuesto en 7 días |
| ms-pedidos | respuestas no-5xx de `/api/v1/pedidos*` / total | 99,9 % | 43,2 | p95 < 500 ms | Consumo del 50 % en 7 días · cualquier `compensacion_pendiente` (registro ERROR) |
| ms-catalogo | respuestas no-5xx / total | 99,95 % | 21,6 | p95 de lecturas < 300 ms | Consumo del 50 % en 24 h |
| ms-inventario | respuestas no-5xx / total (las 3 réplicas sumadas) | 99,9 % | 43,2 | p95 < 300 ms | Consumo del 50 % en 24 h · una réplica sin readiness > 5 min |
| ms-pagos | respuestas no-5xx de `/api/v1/autorizaciones*` / total | 99,8 % | 86,4 | p95 de `POST /api/v1/autorizaciones` < 300 ms | Consumo del 50 % en 7 días · circuito de inventario abierto > 5 min |
| ms-confiabilidad | respuestas no-5xx / total | 99,5 % | 216 | p95 de lecturas < 300 ms | Consumo del 75 % en 7 días (herramienta interna, no bloquea ventas) |

### Por qué estos números

- **ms-catalogo, el más alto (99,95 %):** solo lectura, sin dependencias de negocio, y es lo primero que ve el cliente. Además el BFF lo cachea, así que su disponibilidad percibida es aún mayor.
- **ms-inventario, ms-pedidos y bff-web (99,9 %):** están en el camino de toda compra. Inventario tiene tres réplicas, pero comparten una base PostgreSQL, que es su punto único de falla.
- **ms-pagos (99,8 %), el más bajo del camino de compra:** depende **en serie** de ms-catalogo e inventario. Aunque su propio código fuera perfecto, 0,9995 × 0,999 ≈ **99,85 %** es lo máximo que puede ofrecer; 99,8 % deja un margen pequeño para sus propias fallas. Prometer más que su cadena sería prometer lo que no controla. (DISPONIBILIDAD.md lo justifica con «una pasarela externa»; ms-pagos no llama a ninguna pasarela, ver R2 en [`arquitectura/revision-cruzada-p2.md`](arquitectura/revision-cruzada-p2.md). El valor es el mismo, cambia la razón.)
- **ms-confiabilidad (99,5 %):** herramienta interna de análisis; si cae, nadie deja de comprar.

### Latencia de ms-pagos: 300 ms y no 800 ms

DISPONIBILIDAD.md propone p95 < 800 ms para ms-pagos por la latencia de una pasarela externa. Como esa pasarela no existe (la autorización es la regla `PAGOS_MONTO_MAXIMO`), aquí se mantiene **p95 < 300 ms**: medido en local, `POST /api/v1/autorizaciones` tarda entre 20 y 40 ms con catálogo e inventario respondiendo. Un objetivo de 800 ms no detectaría una degradación de 10 veces. El histograma `pagos_autorizacion_duracion_segundos` tiene una frontera exacta en 0,3 s para medirlo. Si algún día se integra una pasarela real, este SLI se revisa con una nueva versión de este documento.

### Consultas PromQL (métricas expuestas en `/metrics`)

Disponibilidad (ejemplo de ms-pagos; las métricas HTTP usan la convención estable de OpenTelemetry con `http_route`):

```promql
1 - (
  sum(rate(http_server_request_duration_seconds_count{service_name="ms-pagos", http_route=~"/api/v1/autorizaciones.*", http_response_status_code=~"5.."}[30d]))
  /
  sum(rate(http_server_request_duration_seconds_count{service_name="ms-pagos", http_route=~"/api/v1/autorizaciones.*"}[30d]))
)
```

Latencia de ms-pagos, con el histograma propio cuya frontera en 0,3 s existe a propósito:

```promql
sum(rate(pagos_autorizacion_duracion_segundos_bucket{le="0.3"}[30d]))
/
sum(rate(pagos_autorizacion_duracion_segundos_count[30d]))
```

Para los demás servicios se usa su histograma propio de `CONVENCIONES-P2 §6` (`catalogo_consulta_duracion_segundos`, `inventario_reserva_duracion_segundos`, `pedidos_saga_duracion_segundos`, `bff_peticion_duracion_segundos`, `confiabilidad_calculo_duracion_segundos`).

## 3. Disponibilidad que percibe el cliente en una compra

Una compra pasa en serie por bff-web, ms-pedidos, ms-catalogo, ms-inventario y ms-pagos. Si cada uno cumple **justo** su SLO:

| Paso | Cálculo |
|---|---|
| Cadena | 0,999 × 0,999 × 0,9995 × 0,999 × 0,998 |
| Resultado | ≈ **0,99451** (99,45 %) |
| Indisponibilidad percibida | (1 − 0,994511) × 43 200 ≈ **237,1 min/mes** (≈ 4 h) |
| Con 2 réplicas de ms-pagos | 1 − 0,002² = 0,999996 → cadena ≈ 0,996501 → **151,2 min/mes** |

Ningún servicio individual baja de 99,8 %, pero el cliente ve 99,45 %: **cada eslabón suma su indisponibilidad**. El objetivo de cadena de A06 es 99,5 % (216 min): con una sola réplica de pagos **no se cumple** (237,1 > 216); con dos réplicas sí (151,2 < 216). Por eso replicar ms-pagos es la mejora con más impacto: es el eslabón más débil, y su réplica ahorra ≈ 86 min al mes. Además el BFF degrada (sirve el catálogo de su caché si ms-catalogo cae).

## 4. Qué hacer cuando se agota el presupuesto

| Consumo del presupuesto | Acción |
|---|---|
| 50 % antes de la mitad del mes | Alerta al equipo; se revisan las causas (trazas con error en Tempo) |
| 100 % | **Se congelan los despliegues de funcionalidades** del servicio; solo cambios de confiabilidad hasta que vuelva a haber presupuesto |
| Presupuesto casi intacto al final del mes | El SLO puede ser demasiado conservador, o hay margen para desplegar más rápido |

## 5. Cambio en vivo de ejemplo

Si ms-pagos pasara de 99,8 % a **99,9 %**: (1 − 0,999) × 43 200 = **43,2 min/mes**. El presupuesto baja de 86,4 a 43,2 minutos, una reducción del 50 %. Con la cadena actual ms-pagos no podría cumplirlo: sus dependencias solas ya dan ≈ 99,85 %, menos que 99,9 %. Habría que subir primero la disponibilidad de catálogo o inventario.

Si en cambio bajara a 99,5 %: 216 min/mes, y la cadena caería a ≈ 0,99152 → ≈ 366 min/mes.

## 6. Verificación con la medición real (Proyecto final)

Un SLO sin medición es una promesa. Para cada servicio se mide en el clúster kind, con carga de **Locust dentro del clúster** (pasa por el Service y reparte entre las 3 réplicas), y se calcula el SLI con la **misma fórmula** de las consultas PromQL de la sección 2, sumando el `/metrics` de las réplicas.

**Cómo leer los números:** se reportan p50, p95 y p99 con la carga y la duración, nunca el promedio (oculta la cola que sufre el usuario). Una ventana de minutos no mide un SLO de 30 días: lo que demuestra es que, **con esa carga**, el servicio está dentro de su objetivo y cuánto margen le queda.

| Servicio | SLO (disponibilidad · latencia) | Carga | p50 | p95 | p99 | Fallos | ¿Cumple? | Evidencia |
|---|---|---|---|---|---|---|---|---|
| ms-pagos | 99,8 % · p95 < 300 ms | ⏳ | ⏳ | ⏳ | ⏳ | ⏳ | ⏳ | `servicios/ms-pagos/evidencias/06-locust-resumen.txt`, `06-sli-metricas.txt` |
| ms-catalogo, ms-inventario, ms-pedidos, bff-web, ms-confiabilidad | sección 2 | — | — | — | — | — | 🟡 pendiente de cada dueño (F5 de su ficha) | — |
