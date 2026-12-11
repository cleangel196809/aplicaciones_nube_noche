# ADR-P3-01 · Reservar la Idempotency-Key en la base compartida antes de cobrar

- **Estado:** aceptada
- **Fecha:** 2026-12-06
- **Autor:** Andrés Camilo Cortés Vela (A03)
- **Relacionada con:** ADR-004 (una base por servicio), ADR-014 del proyecto

## Contexto

En el Parcial 2 la idempotencia de `POST /api/v1/autorizaciones` usaba un `asyncio.Lock` por clave **dentro del proceso**, y registraba la clave **después** de cobrar. Con una sola réplica bastaba. En el Proyecto final ms-pagos corre con **3 réplicas** y se actualiza con `RollingUpdate`: un cliente que reintenta (por timeout o porque su pod se apagó) puede caer en **otro pod**. Dos pods podían pasar a la vez la búsqueda de la clave, cobrar los dos y registrar después: **doble cobro**. Es la pregunta de la ficha: «¿Cómo garantiza que un rollout no duplique un cobro en curso?».

## Alternativas consideradas

1. **Afinidad de sesión** en el Service (`sessionAffinity: ClientIP`).
   - A favor: no toca el código.
   - En contra: no sirve si el pod muere (que es justo el caso del rollout) ni detrás de un perímetro que cambia la IP de origen.
2. **Candado distribuido** (Redis, `SET NX`).
   - A favor: patrón conocido.
   - En contra: agrega otro servicio de respaldo, con su propia disponibilidad y su propia caída, solo para esto.
3. **Reservar la clave en la base del servicio** (`INSERT` sobre la clave primaria) **antes** de cobrar.
   - A favor: la base ya existe y ya es compartida por las 3 réplicas; la atomicidad la da la clave primaria.
   - En contra: una escritura más por pago y hay que manejar reservas huérfanas.

## Decisión

Alternativa 3. Flujo en `app/servicios/autorizaciones.py::_autorizar_idempotente`:

1. Se genera el `autorizacion_id` y se **reserva** la clave con ese id (`AlmacenIdempotenciaSQL.reservar`).
2. Si la reserva es de otro pod: se devuelve el pago ya hecho (`Idempotent-Replayed: true`) o, si todavía no existe, **`409` con `Retry-After: 1`** («en curso»).
3. Si el cobro falla (402, 409 por stock, 503), la reserva se **libera** para que el cliente pueda reintentar.
4. Una reserva sin pago de más de **30 s** se considera huérfana (el pod murió a la mitad) y se toma de nuevo.

## Consecuencias

**Positivas**
- Ningún reintento produce dos cobros, aunque caiga en otro pod o durante un rollout.
- El estado vive en PostgreSQL (factor VI): los pods son desechables.

**Negativas**
- Una escritura adicional por autorización (medida dentro del p95 de Locust del README).
- Durante 30 s una clave huérfana responde `409`; el cliente reintenta con `Retry-After`.

## Evidencia

- `tests/test_p3_idempotencia_replicas.py::test_dos_pods_con_la_misma_clave_cobran_una_sola_vez` (SQLite y PostgreSQL real en CI): dos instancias del servicio, misma base, misma clave a la vez → **un** pago y un `409`.
- `test_si_el_cobro_falla_la_clave_queda_libre_para_reintentar`, `test_reserva_huerfana_de_un_pod_muerto_se_recupera`, `test_reserva_reciente_sin_pago_responde_en_curso`.
