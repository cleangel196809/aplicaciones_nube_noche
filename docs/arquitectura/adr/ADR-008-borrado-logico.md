# ADR-008 · Borrado lógico frente a físico, decidido por recurso

- **Estado:** aceptada
- **Fecha:** 2026-11-28
- **Autor:** Andrés Camilo Cortés Vela (A11)
- **Relacionada con:** ADR-004 (una base por servicio)

## Contexto

El Parcial 2 completa el CRUD de cada servicio, y con él aparece `DELETE`. Borrar una fila es irreversible; en MercadoAndino hay recursos que son **hechos de negocio** (un pago ocurrió, aunque luego se anule), recursos que otros servicios **referencian** (un SKU que aparece en pedidos viejos) y recursos que son solo **cálculos** reproducibles. Una sola regla para todos sería incorrecta para alguno.

## Alternativas consideradas

1. **Borrado físico siempre** (`DELETE FROM …`).
   - A favor: simple; la base no crece con basura.
   - En contra: se pierde la auditoría; un pedido viejo queda apuntando a un producto que ya no existe; un pago borrado no se puede explicar ante un reclamo.
2. **Borrado lógico siempre** (`activo=false` o `eliminado_en`).
   - A favor: todo es recuperable y auditable.
   - En contra: cada consulta debe filtrar los inactivos (un olvido muestra datos «borrados»); la base crece; para datos personales puede contradecir el derecho de supresión (Ley 1581 de 2012).
3. **Decidir por tipo de recurso** según qué representa.
   - A favor: cada recurso recibe la semántica correcta.
   - En contra: hay que documentar y explicar la regla de cada servicio (esta ADR).

## Decisión

**Por recurso (alternativa 3):**

| Recurso | `DELETE` | Por qué |
|---|---|---|
| Producto (ms-catalogo) | **Lógico**: `activo=false`, restauración con `POST …/restauracion`; el SKU sigue ocupado | Lo referencian pedidos y pagos históricos; un SKU reutilizado mezclaría historias |
| Autorización de pago (ms-pagos) | **Prohibido**: `405` con `Allow: GET`; se **anula** con `PUT …/anulacion` | Un pago es un hecho contable: la anulación queda como evento con quién y cuándo, nunca desaparece |
| Eventos de auditoría (ms-pagos, ajustes de inventario) | **Prohibido**: solo se agregan | Un historial que se puede editar no es auditoría |
| Pedido (ms-pedidos) | **Físico**, solo si está `CANCELADO` o `ANULADO` (409 si está `CONFIRMADO`) | Un pedido terminal ya dejó su rastro en pagos e inventario; borrarlo no rompe la contabilidad |
| Existencia (ms-inventario) | **Físico**, 409 si tiene reservas activas | Sin reservas no hay referencias vivas |
| Escenario (ms-confiabilidad) | **Físico** | Es un cálculo reproducible, no un hecho de negocio (A06) |

## Consecuencias

**Positivas**
- Ningún reclamo de pago queda sin explicación: `GET /api/v1/autorizaciones/{id}/eventos` muestra quién autorizó y quién anuló.
- Los pedidos y pagos históricos siempre encuentran su producto.

**Negativas**
- Catálogo debe filtrar `activo=true` en todas sus lecturas salvo `incluir_inactivos=true`.
- Las tablas de pagos y eventos crecen para siempre (trabajo futuro: archivado por antigüedad).
- Cada cliente debe conocer la regla de cada recurso (está en el README de cada servicio y en esta ADR).

## Evidencia en el repositorio

- `servicios/ms-pagos/app/rutas/autorizaciones.py` (`DELETE` → 405 con `Allow`) · `app/dominio.py` (`anular()` idempotente; `Evento` inmutable).
- `servicios/ms-pagos/tests/test_crud_p2.py::test_delete_responde_405_con_allow` y `test_eventos_registran_autorizacion_y_una_sola_anulacion`.
- Fichas `paquetes-p2/A01` (regla 1), `A04` (contrato `DELETE`), `A06` (contrato `DELETE`).
