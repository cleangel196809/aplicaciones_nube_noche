# ADR-007 · Observabilidad con OpenTelemetry (trazas, registros y métricas)

- **Estado:** aceptada
- **Fecha:** 2026-11-28
- **Autor:** Andrés Camilo Cortés Vela (A11)

## Contexto

Una compra atraviesa cinco servicios. Cuando un cliente reporta «mi pago falló a las 3:14», en el Parcial 1 había que abrir cinco consolas y adivinar qué línea de registro correspondía a esa compra. El Parcial 2 exige poder seguir **una** petición de punta a punta, medir SLI y defender SLO con números (`docs/SLO.md`).

## Alternativas consideradas

1. **Solo registros por servicio** (lo del Parcial 1).
   - A favor: ya existe.
   - En contra: sin un identificador común no se correlacionan; no hay tiempos por salto ni métricas agregadas.
2. **Herramienta propietaria con agente** (Datadog, New Relic, Dynatrace).
   - A favor: todo integrado, poco esfuerzo.
   - En contra: costo por host; dependencia de un proveedor; los SDK propietarios quedan dentro del código.
3. **Prometheus + Jaeger con sus SDK propios.**
   - A favor: abierto y maduro.
   - En contra: dos instrumentaciones distintas en el código; cambiar el *backend* obliga a cambiar el código.
4. **OpenTelemetry** (SDK estándar, vendor-neutral) + Collector + Tempo/Loki/Prometheus + Grafana.
   - A favor: una sola instrumentación para trazas y métricas; el *backend* se cambia en el Collector sin tocar el código; propagación estándar `traceparent` (W3C) entre servicios; instrumentación automática de FastAPI y httpx.
   - En contra: más contenedores; los paquetes de instrumentación aún cambian de versión (convenciones semánticas en transición).

## Decisión

**OpenTelemetry (alternativa 4):**

- **Recurso:** `service.name` = nombre en Consul, `service.version` = 2.0.0, `deployment.environment` = entorno.
- **Trazas:** instrumentación automática de FastAPI (tramo del servidor) y httpx (tramos hijos y `traceparent`), más **un tramo manual por caso de uso** con nombre fijo (`pagos.autorizar`, `pedidos.saga`, `bff.compra`) y los valores como atributos. Exportación **en lotes** (`BatchSpanProcessor`) por OTLP/gRPC al Collector :4317, para no bloquear la petición.
- **Registros:** structlog en JSON con `servicio`, `request_id`, `trace_id`, `span_id`; `X-Request-Id` nace en el borde y viaja en cada llamada; un filtro **censura** tokens, tarjetas, documentos, correos y teléfonos.
- **Métricas:** tres propias por servicio con nombres exactos (`CONVENCIONES-P2 §6`) y **atributos de baja cardinalidad** (nada de `sku`, ids ni usuarios), expuestas en `/metrics` para Prometheus. Las métricas HTTP usan la convención estable (`http_route` con la plantilla, no el id).

## Consecuencias

**Positivas**
- Con el `trace_id` de una línea de registro se abre en Tempo la traza completa bff-web → ms-pedidos → catálogo, inventario y pagos.
- Los SLI salen directamente de las métricas (histograma con frontera en 0,3 s para el SLO de latencia).
- Cambiar Tempo por otro *backend* es configurar el Collector.

**Negativas**
- Sobrecosto pequeño por petición (tramos y contadores) y más contenedores en compose.
- Un atributo de alta cardinalidad mal puesto puede tumbar Prometheus: se revisa en las pruebas.
- Sin muestreo, en producción el volumen de trazas sería grande (trabajo futuro: muestreo por cola en el Collector).

## Evidencia en el repositorio

- `servicios/ms-pagos/app/observabilidad.py` · `app/metricas.py` · tramo `pagos.autorizar` en `app/servicios/autorizaciones.py`.
- `servicios/ms-pagos/tests/test_observabilidad_p2.py` (registro con `request_id`/`trace_id`, censura, el token nunca sale en los registros, nombres exactos de métricas, sin atributos de alta cardinalidad, traza con hijos a catálogo e inventario, `http_route` con plantilla).
- `servicios/ms-pagos/README.md` § Observabilidad y SLI/SLO.
