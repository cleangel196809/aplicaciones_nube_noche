# ADR-004 · Una base de datos por servicio

- **Estado:** aceptada
- **Fecha:** 2026-11-28
- **Autor:** Andrés Camilo Cortés Vela (A11)
- **Relacionada con:** ADR-003 (saga orquestada), ADR-008 (borrado lógico)

## Contexto

En el Parcial 1 cada servicio guardaba sus datos en memoria: un reinicio borraba los pagos y, con ellos, las claves de idempotencia (un reintento después del reinicio podía **cobrar dos veces**). El Parcial 2 exige persistencia real. La pregunta de arquitectura no es «¿qué motor?», sino **¿quién es dueño de cada dato y quién puede leerlo?**

Fuerzas: autonomía de despliegue de cada equipo, aislamiento de fallos (si cae la base de catálogo no debe caer la facturación: requerimiento original del cliente), consistencia de las reservas entre las tres réplicas de inventario y el tiempo del parcial.

## Alternativas consideradas

1. **Una base compartida por todos los servicios** (un PostgreSQL con todas las tablas).
   - A favor: una sola conexión que administrar; *joins* fáciles («pedidos con su precio»); transacciones que abarcan varias tablas.
   - En contra: **acoplamiento por la base**: si catálogo cambia una columna, se rompe pedidos sin que nadie cambie un contrato HTTP; un servicio puede leer o escribir datos de otro saltándose sus reglas (por ejemplo, restar stock sin pasar por la reserva atómica); un solo punto de falla para toda la plataforma.
2. **Una base por servicio** (cada servicio dueño exclusivo de su esquema; los demás solo acceden por su API).
   - A favor: cada servicio cambia su esquema sin coordinar; el aislamiento de fallos es real; se cumple la tabla de decisión de la semana 2 (core = «dueño exclusivo de una colección»).
   - En contra: no hay *joins* ni transacciones entre servicios (se necesita una saga); datos duplicados a propósito (el precio congelado en el pedido); más piezas que operar.
3. **Un servidor de base con un esquema por servicio** (mismo PostgreSQL, esquemas y usuarios separados).
   - A favor: menos contenedores; el aislamiento lógico se impone con permisos.
   - En contra: el aislamiento de **fallos** no existe (cae el servidor y caen todos); es fácil que alguien termine dando permisos cruzados «para un reporte».

## Decisión

**Una base por servicio** (alternativa 2), con SQLModel detrás de un `Protocol` y el motor elegido por configuración (`<PFX>_TIPO_REPOSITORIO`, `<PFX>_URL_BD`):

| Servicio | Base | Por qué ese motor |
|---|---|---|
| ms-catalogo, ms-pagos, ms-pedidos, ms-confiabilidad | SQLite en un volumen propio | Una instancia por servicio en el parcial: suficiente y sin servidor que operar |
| ms-inventario (3 réplicas) | **Un** PostgreSQL | Las réplicas son el **mismo** servicio y deben reservar de forma atómica sobre los mismos datos (A02 reglas 3 y 4). Una base por **servicio**, no por **réplica** |

Ningún servicio abre la base de otro. Si ms-pagos necesita el precio, llama a `GET /api/v1/productos/{sku}`.

## Por qué es una ADR y no un detalle de implementación

Porque **cambiarla después cuesta casi tanto como reescribir el sistema** y afecta a todos los equipos: define cómo se comunican los servicios (API y no tablas), obliga a la saga en lugar de transacciones (ADR-003), decide qué datos se duplican y fija el límite de cada contexto delimitado. Un detalle de implementación (SQLite o PostgreSQL dentro de un servicio) se cambia con una variable de entorno; esta decisión no.

## Consecuencias

**Positivas**
- La idempotencia sobrevive al reinicio: `servicios/ms-pagos/tests/test_persistencia_sql.py::test_idempotencia_sobrevive_al_reinicio`.
- Cada servicio puede cambiar su motor sin tocar a los demás (cambio en vivo de A02: `INVENTARIO_URL_BD` de SQLite a PostgreSQL).
- Una base caída degrada solo a su servicio; `/health/ready` lo detecta y Consul deja de enviarle tráfico.

**Negativas**
- Consistencia **eventual** entre servicios: durante una compra, el disponible baja antes de que el pago se confirme.
- Reportes que cruzan dominios (ventas por categoría) necesitan componer APIs o un almacén analítico aparte.
- Más volúmenes y respaldos que administrar.

**Trabajo futuro:** migraciones versionadas (Alembic) en lugar de `create_all`; respaldo de los volúmenes; un *outbox* para publicar eventos de forma confiable (semana 6).

## Evidencia en el repositorio

- `servicios/ms-pagos/app/repositorios/base.py` (Protocol) · `sql.py` (tablas propias: `autorizaciones`, `eventos_autorizacion`, `claves_idempotencia`) · `memoria.py`.
- `servicios/ms-pagos/.gitignore` (la base local `data/` no se versiona).
- `docs/arquitectura/c4/C4-2-contenedores.md` (ninguna flecha cruza a la base de otro servicio).
