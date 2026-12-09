# ADR-012 · RollingUpdate con maxUnavailable 0 y maxSurge 1

- **Estado:** aceptada
- **Fecha:** 2026-12-06
- **Autor:** Andrés Camilo Cortés Vela (A11)
- **Relacionada con:** ADR-011 (sondas), ADR-P3-02 de ms-pagos (apagado elegante)

## Contexto

El cliente exige actualizar sin cortar el tráfico y poder volver atrás. Hay que elegir la estrategia de despliegue de los seis servicios.

## Alternativas consideradas

1. **Recreate**: baja todas las réplicas y sube las nuevas.
   - En contra: corte total durante el arranque; inaceptable.
2. **Azul-verde**: un segundo Deployment completo y se cambia el selector del Service.
   - A favor: reversión instantánea.
   - En contra: duplica los recursos (6 servicios × 3 réplicas más) en un clúster kind de un nodo; y en pagos, las dos versiones comparten base, así que el cambio de esquema debe ser compatible de todas formas.
3. **Canario** (10 % del tráfico a la versión nueva).
   - A favor: limita el daño de una versión mala.
   - En contra: necesita pesos en el perímetro (HTTPRoute de A09) y métricas para decidir; es la extensión opcional de A09.
4. **RollingUpdate** con `maxUnavailable: 0` y `maxSurge: 1`.

## Decisión

Alternativa 4. Siempre hay al menos 3 réplicas listas: primero se crea una nueva y solo cuando pasa la readiness se retira una vieja. `revisionHistoryLimit: 5` conserva las versiones para `kubectl rollout undo`. Un `PodDisruptionBudget` (`minAvailable: 2`) protege también ante un `kubectl drain`.

## Consecuencias

**Positivas**
- Cero respuestas 5xx con carga activa durante `set image` y `rollout undo` (evidencia de ms-pagos).
- No requiere recursos dobles.

**Negativas**
- Durante el rollout conviven dos versiones: los contratos y la base deben ser compatibles hacia atrás (por eso las pruebas de contrato, ADR-013).
- Una versión mala llega a todos los pods en un minuto; se mitiga con las puertas de CI y con `rollout undo`.

## Evidencia en el repositorio

`servicios/ms-pagos/k8s/deployment.yaml`, `k8s/pdb.yaml`; `evidencias/04-rollout-undo.txt` (duración del rollout, historial y respuestas 5xx contadas por Locust).
