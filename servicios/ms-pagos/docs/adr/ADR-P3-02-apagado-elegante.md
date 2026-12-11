# ADR-P3-02 · Apagado elegante: 30 s de gracia = 5 s preStop + 20 s uvicorn + 5 s de margen

- **Estado:** aceptada
- **Fecha:** 2026-12-06
- **Autor:** Andrés Camilo Cortés Vela (A03)

## Contexto

En cada rollout, Kubernetes envía `SIGTERM` al pod viejo y, pasado `terminationGracePeriodSeconds`, lo mata con `SIGKILL`. Una autorización a la mitad (ya consultó catálogo e inventario, va a guardar) no debe cortarse. Además, el Service tarda unos segundos en sacar al pod de sus endpoints: si el proceso deja de aceptar conexiones de inmediato, llegan peticiones a un pod que ya no las atiende.

## Alternativas consideradas

1. **Valores por omisión** (30 s de gracia, sin `preStop`, uvicorn sin límite de apagado).
   - En contra: sin `preStop`, durante ~1-2 s el Service sigue enviando tráfico a un proceso que cerró su socket (errores de conexión durante el rollout).
2. **Gracia larga (120 s)**.
   - En contra: un rollout de 3 réplicas tardaría minutos y un pod colgado retrasaría todo.
3. **Presupuesto explícito**: `preStop: sleep 5` + `PAGOS_APAGADO_SEGUNDOS=20` (uvicorn `timeout_graceful_shutdown`) < `terminationGracePeriodSeconds: 30`.

## Decisión

Alternativa 3. El `CMD` del Dockerfile va en **forma exec** (`["python", "-m", "app"]`): Python es el PID 1 y recibe el `SIGTERM` directamente (en forma shell lo recibiría `/bin/sh`, que no lo reenvía). El presupuesto del pago más lento es el `PAGOS_TIMEOUT_READ` de 3 s con reintentos dentro del mismo presupuesto, así que 20 s sobran.

## Consecuencias

- **Positiva:** cero 5xx durante `set image` y `rollout undo` con carga (ver `evidencias/04-rollout-undo.txt`).
- **Negativa:** cada pod tarda hasta 25 s en irse; un rollout de 3 réplicas con `maxSurge: 1` dura del orden de un minuto.
- **Cambio en vivo propuesto en la ficha:** bajar `terminationGracePeriodSeconds` a 3 s y repetir el rollout con carga. Lo esperado es ver errores de conexión, porque el `SIGKILL` llega antes de que terminen el `preStop` y el apagado de uvicorn.

## Evidencia

`k8s/deployment.yaml` (comentarios del presupuesto), `app/__main__.py` (`timeout_graceful_shutdown`), `k8s/configmap.yaml` (`PAGOS_APAGADO_SEGUNDOS`), `evidencias/04-rollout-undo.txt`.
