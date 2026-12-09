# ADR-011 · Tres sondas: liveness solo del proceso, readiness con la base

- **Estado:** aceptada
- **Fecha:** 2026-12-06
- **Autor:** Andrés Camilo Cortés Vela (A11)
- **Relacionada con:** ADR-004 (una base por servicio), ADR-006 (resiliencia)

## Contexto

Kubernetes decide con sondas si reinicia un contenedor (liveness), si le envía tráfico (readiness) y si ya terminó de arrancar (startup). Un error común es usar la misma comprobación «profunda» para todo: si la base cae, la liveness falla en las tres réplicas, Kubernetes las reinicia en bucle y una falla parcial (sin base no se puede cobrar, pero sí responder 503 rápido) se convierte en caída total.

## Alternativas consideradas

1. **Una sola sonda** que consulta la base, usada para liveness y readiness.
   - En contra: reinicios en cascada cuando la base tiene un problema; `CrashLoopBackOff`.
2. **Solo liveness** (sin readiness).
   - En contra: el Service envía tráfico a pods que aún no conectaron con la base o que la perdieron.
3. **Tres sondas con responsabilidades separadas.**

## Decisión

Alternativa 3, igual en los seis servicios (contrato de despliegue §7):

| Sonda | Ruta | Qué comprueba | Tiempos (ms-pagos) |
|---|---|---|---|
| `startupProbe` | `/health/live` | El proceso arrancó | cada 2 s, hasta 30 fallos (60 s) |
| `livenessProbe` | `/health/live` | El proceso responde; **nunca** la base ni otros servicios | cada 10 s, 3 fallos |
| `readinessProbe` | `/health/ready` | `SELECT 1` en su base; 503 si falla | cada 5 s, 2 fallos (sale del Service en ~10 s) |

Las dependencias de negocio (catálogo, inventario) **no** entran en readiness: si inventario cae, ms-pagos debe seguir listo para responder 503 en milisegundos con el circuito abierto, no desaparecer del Service.

## Consecuencias

**Positivas**
- Con la base caída, los pods quedan `NotReady` y `RESTARTS` no cambia; cuando vuelve, regresan solos.
- El arranque lento (primer acceso a la base) no dispara reinicios gracias a `startupProbe`.

**Negativas**
- Un proceso que responde HTTP pero tiene un hilo bloqueado no se detecta; se acepta (sin evidencia de que ocurra).

## Evidencia en el repositorio

- `servicios/ms-pagos/k8s/deployment.yaml`, `app/rutas/salud.py`.
- `evidencias/08-readiness.txt`: PostgreSQL en 0 réplicas → pods `NotReady`, `REINICIOS` sin cambio (verificación 11 de `e2e-k8s.sh`).
