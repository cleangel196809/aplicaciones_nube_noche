# ADR-0008 · Sondas: vida solo mira el proceso y «listo» solo mira lo propio

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0016 (circuito hacia la base), ADR-0019 (circuito del BFF)

## Contexto

El enunciado prohíbe una `livenessProbe` que consulte dependencias (F2 baja a «Parcial») y pide
dos verificaciones que dependen de cómo se definan las sondas: la 10 (ms-inventario en 0 réplicas:
pedidos responde 503 en menos de 1 s) y la 11 (base caída: pods NotReady y RESTARTS sin cambios).

## Decisión

Elegí **tres sondas con responsabilidades separadas** frente a una sola sonda de «salud» que lo
revise todo, porque el requisito era que una falla ajena nunca reinicie ni saque de servicio a un
pod sano:

| Sonda | Ruta | Qué mira | Si falla |
|---|---|---|---|
| startupProbe | `/health/live` | Que el proceso arrancó (hasta 60 s) | Kubernetes espera; no mata antes de tiempo |
| livenessProbe | `/health/live` | Solo el proceso, nunca la red | Reinicia el contenedor |
| readinessProbe | `/health/ready` | Solo lo PROPIO: ms-confiabilidad mira su base; los simuladores no tienen base | Sale del Service, sin reinicio |

Ningún servicio deja de estar «listo» porque caiga OTRO servicio: de eso se encargan el circuito y
el 503 rápido con `Retry-After`. Además, cada pod espera 5 s en `preStop` antes del SIGTERM, para
que el Service y Traefik lo saquen de la lista sin cortar peticiones.

## Consecuencias

- Verificación 10: con inventario en 0 réplicas, pedidos sigue listo y responde 503 en
  milisegundos con el circuito abierto, en vez de desaparecer del Service (eso sería una cascada).
- Verificación 11: con la base de ms-confiabilidad caída, sus pods pasan a NotReady con RESTARTS
  en 0 y vuelven a 3/3 en 16 s cuando la base regresa.
- Verificación 7: la actualización progresiva con `maxUnavailable: 0` y `preStop` da cero 5xx con
  carga activa.
- **Costo:** un pod «listo» puede fallar peticiones si su dependencia está caída. **Mitigación:**
  esas peticiones fallan rápido (503 en milisegundos, no 2 s de timeout) y con un mensaje claro;
  el circuito deja de golpear a la dependencia mientras se recupera.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Liveness que consulta la base | Prohibido: una caída de la base reinicia en bucle todos los pods |
| Readiness que mira los servicios de los que depende | Cae inventario → pedidos sale del Service → el BFF también... cascada |
| Sin startupProbe (initialDelaySeconds) | Un arranque lento hace que liveness mate el pod antes de que termine de arrancar |
