# ADR-0011 · Pruebas de contrato en cada push; extremo a extremo solo para 3 o 4 recorridos

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0012 (tubería con puertas), ADR-0004 (simuladores). Detalle en
  [`docs/TUBERIA.md`](../TUBERIA.md).

## Contexto

La pregunta detonadora de la semana 9: una tubería desplegó un cambio que dejó a pedidos
devolviendo 500 durante cuarenta minutos. Lo típico es que un servicio cambie lo que responde
(por ejemplo, inventario renombra `disponible` a `stock`), sus propias pruebas sigan verdes porque
también las actualizó, y el que se rompe es el CONSUMIDOR, en producción.

Había dos formas de atraparlo antes de desplegar: probar cada caso de extremo a extremo en un
clúster, o probar los contratos entre servicios sin levantar el sistema.

## Decisión

Elegí **pruebas de contrato como puerta de CADA push** (Schemathesis sobre los seis openapi.json y
Pact entre pedidos e inventario) y **solo tres o cuatro recorridos críticos de extremo a extremo en
kind**, frente a probar cada caso de extremo a extremo, porque el requisito era detectar la ruptura
antes del despliegue, en minutos y sin pruebas intermitentes.

- **Schemathesis** genera peticiones válidas e inválidas para cada ruta y revisa que cada servicio
  cumpla SU openapi.json (códigos, esquema de la respuesta, 4xx ante datos inválidos, 401 sin token).
- **Pact** guarda lo que pedidos REALMENTE envía y lee de inventario (4 interacciones: reserva que
  alcanza, que no alcanza, SKU inexistente y la liberación de la saga) y se lo exige a inventario.
  Schemathesis solo no basta: si inventario cambia `disponible` por `stock` y regenera su openapi,
  sigue cumpliendo su propio contrato... y pedidos se rompe.
- **Extremo a extremo** (`scripts/e2e-k8s.sh` en kind): compra por el perímetro, seguridad 401/403,
  actualización progresiva y reversión con carga, y caída de una dependencia. Corre en los PR hacia
  main, en main, cada noche y a mano; no en cada push.

## Consecuencias

- La ruptura a propósito está automatizada: la etapa «contrato» renombra `disponible` → `stock` en
  el inventario y exige que la verificación de Pact FALLE (si pasara, la tubería no protege nada).
  El verificador dice exactamente qué se rompió: *Actual map is missing the following keys:
  disponible*, en las dos interacciones que lo leen.
- La etapa de contrato tarda 1 min 3 s y corre sin red ni Docker; kind tarda 10 min 30 s (corrida
  completa del 5 de diciembre, tiempos por etapa en `docs/TUBERIA.md` §2).
- Respuesta a la pregunta detonadora: a esa tubería le faltaban (1) un contrato consumidor-productor
  que detuviera el cambio ANTES de construir imágenes, (2) una actualización progresiva con
  readiness y `rollout status` con tiempo límite que se detuviera sola, y (3) una verificación
  después de desplegar con reversión (`rollout undo`). Este flujo tiene las tres.
- **Costo:** el contrato no prueba la red real, las sondas, el DNS ni Traefik. **Mitigación:** eso
  lo cubren las 12 verificaciones en kind antes de fusionar a main y cada noche.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Un E2E por cada caso | 30 minutos por corrida y muchas piezas que fallan por tiempos: se vuelven intermitentes y la gente las ignora |
| Solo Schemathesis | No ve lo que el consumidor usa: el cambio `disponible` → `stock` pasaría |
| Solo pruebas unitarias de cada servicio | Cada equipo prueba su lado con sus supuestos; nadie prueba el acuerdo entre los dos |
| Pact Broker con `can-i-deploy` | Lo ideal entre repositorios; aquí todo vive en un repo y el archivo del pacto se versiona al lado |
