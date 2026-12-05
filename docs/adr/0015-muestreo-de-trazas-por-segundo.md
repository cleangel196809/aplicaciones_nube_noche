# ADR-0015 · Muestreo de trazas con un tope por segundo en vez de trazar todo

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0018 (carga dentro de kind)

## Contexto

La verificación 12 pide una traza con tres o más servicios en Tempo Y el p95 de la carga dentro
del SLO (300 ms). Con el 100 % de las peticiones trazadas, la carga de Locust subió el p95 de
34 ms a 380 ms: exportar los tramos le quitaba la CPU al BFF y a pedidos (cada réplica tiene un
límite de 500m).

## Decisión

Elegí **un muestreador propio con tope por segundo** (`MuestreoPorSegundo` en
`simulador/comun.py`: una cubeta de fichas, 2 trazas nuevas por segundo y por réplica, dentro de
`ParentBased`) frente a trazar todo o a un porcentaje fijo, porque el requisito era tener SIEMPRE
trazas para diagnosticar sin que observar rompa el SLO.

- Con poco tráfico se traza todo (una compra suelta nunca queda sin traza).
- Con carga, el costo de observar queda acotado: como máximo 2 trazas por segundo por réplica.
- `ParentBased`: si la petición ya trae un `traceparent` muestreado, se respeta. Así una compra
  muestreada en el BFF queda COMPLETA en los cinco servicios, no a pedazos.

## Consecuencias

- Verificación 12 en verde: una traza con los seis servicios en Tempo y p95 de 58 ms en la carga
  de esa verificación.
- El tope se cambia por ConfigMap (`<SERVICIO>_TRAZAS_POR_SEGUNDO`) sin reconstruir la imagen.
- **Costo:** con carga se pierden trazas, y la traza de una petición lenta puede no estar.
  **Mitigación:** las métricas y los registros JSON sí cubren el 100 % (cada línea con `trace_id`);
  si hiciera falta guardar las lentas, el siguiente paso es muestreo de cola en el Collector.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Trazar el 100 % | Medido: p95 de 380 ms con carga, fuera del SLO |
| Porcentaje fijo (`TraceIdRatioBased` al 10 %) | Con poco tráfico una compra suelta puede quedar sin trazar justo cuando se quiere mostrar |
| Muestreo de cola en el Collector | Decide con la traza completa, pero los servicios igual pagan exportar el 100 % de los tramos |
