# UML · Los dos casos de uso críticos (v3)

Los dos casos de uso que generan o devuelven dinero son los críticos: si fallan, el cliente pierde plata o confianza. El Proyecto final les agrega una condición nueva: **deben sobrevivir al reemplazo de pods** (rollout, caída de una réplica).

## Diagrama de casos de uso

```mermaid
flowchart LR
    ana(["👤 ana.cliente<br/>(pedidos:crear, pedidos:cancelar)"])
    omar(["👤 omar.operador"])
    k8s(["⚙️ Kubernetes<br/>(rollout, reemplazo de pods)"])
    subgraph sistema["MercadoAndino v3"]
      cu1(("CU1 · Comprar en un paso"))
      cu2(("CU2 · Cancelar una compra"))
      inc1(("Reservar inventario"))
      inc2(("Autorizar el pago<br/>(idempotente)"))
      inc3(("Anular el pago"))
      inc4(("Liberar la reserva"))
    end
    ana --> cu1 & cu2
    omar -. consulta pagos .-> inc2
    cu1 -. «include» .-> inc1 & inc2
    cu2 -. «include» .-> inc3 & inc4
    k8s -. puede reemplazar el pod<br/>a mitad de un caso .-> cu1
```

| Caso | Secuencia detallada | Qué garantiza en Kubernetes | Prueba que lo respalda |
|---|---|---|---|
| CU1 · Comprar | [`UML-secuencia-compra-token.md`](UML-secuencia-compra-token.md) | El reintento del cliente nunca cobra dos veces (secuencia de abajo) | `servicios/ms-pagos/tests/test_p3_idempotencia_replicas.py` |
| CU2 · Cancelar | [`UML-secuencia-cancelacion.md`](UML-secuencia-cancelacion.md) | La anulación es idempotente: repetirla en otro pod deja un solo evento | `servicios/ms-pagos/tests/test_crud_p2.py::test_eventos_registran_autorizacion_y_una_sola_anulacion` |

## Secuencia nueva · Reintento de pago durante un rollout

El pod A recibe el pago y Kubernetes lo reemplaza (rollout) antes de que el cliente reciba la respuesta. El cliente reintenta con la **misma** `Idempotency-Key` y el Service lo envía al pod B.

```mermaid
sequenceDiagram
    autonumber
    participant P as ms-pedidos
    participant A as ms-pagos (pod A, saliendo)
    participant B as ms-pagos (pod B, nuevo)
    participant DB as pagos-db (PostgreSQL)
    participant I as ms-inventario
    P->>A: POST /autorizaciones · Idempotency-Key k1
    A->>DB: INSERT clave k1 → id X (reserva)
    DB-->>A: ok (A es el dueño)
    A->>I: GET /existencias (token propagado)
    Note over A: SIGTERM: preStop 5 s, el Service deja de enviarle tráfico
    P--xA: timeout del cliente (no llegó la respuesta)
    P->>B: reintento · misma Idempotency-Key k1
    B->>DB: INSERT clave k1 → id Y
    DB-->>B: clave primaria duplicada: dueño X
    B->>DB: SELECT autorización X
    alt A todavía no guardó el pago
      B-->>P: 409 «en curso» · Retry-After 1
      A->>DB: guarda pago X (uvicorn termina lo que estaba en curso)
      P->>B: reintento tras 1 s
      B->>DB: SELECT autorización X
    end
    B-->>P: 201 pago X · Idempotent-Replayed true
    Note over P,DB: Un solo cobro (X), aunque la petición pasó por dos pods
```
