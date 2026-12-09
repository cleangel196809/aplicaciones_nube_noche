# ADR-014 · La idempotencia se decide en la base del servicio, no en el proceso

- **Estado:** aceptada
- **Fecha:** 2026-12-06
- **Autor:** Andrés Camilo Cortés Vela (A11)
- **Relacionada con:** ADR-004 (una base por servicio), ADR-012 (RollingUpdate); detalle en `servicios/ms-pagos/docs/adr/ADR-P3-01-reserva-idempotencia.md`

## Contexto

Con 3 réplicas y actualizaciones progresivas, cualquier estado guardado en memoria del proceso (candados, cachés de idempotencia, contadores) deja de ser fiable: el siguiente reintento puede llegar a otro pod. En el Parcial 2, ms-pagos y ms-pedidos protegían la `Idempotency-Key` con un candado por proceso.

## Alternativas consideradas

1. **Afinidad de sesión** (`sessionAffinity: ClientIP`). En contra: no resiste la muerte del pod, que es justo el caso del rollout.
2. **Candado distribuido en Redis.** En contra: un servicio de respaldo más, con su propia disponibilidad, solo para esto.
3. **Reserva atómica en la base del servicio** (clave primaria) antes de ejecutar el efecto, liberada si el efecto falla y con vencimiento para reservas huérfanas.

## Decisión

Alternativa 3 para toda operación con efecto que acepte `Idempotency-Key` (pagos y pedidos). El estado vive en el servicio de respaldo (factor VI); los pods son desechables.

## Consecuencias

**Positivas:** un reintento nunca produce dos efectos, aunque cambie de pod. **Negativas:** una escritura adicional por operación; un reintento concurrente recibe `409` con `Retry-After` en lugar de esperar.

## Evidencia en el repositorio

`servicios/ms-pagos/app/repositorios/sql.py::AlmacenIdempotenciaSQL.reservar`; `tests/test_p3_idempotencia_replicas.py` (con PostgreSQL real en CI).
