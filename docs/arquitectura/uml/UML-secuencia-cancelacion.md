# UML · Secuencia · Cancelación (saga inversa) con falla a la mitad

`ana.cliente` cancela un pedido `CONFIRMADO`. La cancelación es la **saga inversa** de la compra: dos pasos en orden, cada uno con reintento y jitter (`A04` regla 2):

1. anular la autorización en ms-pagos (`PUT …/anulacion`, idempotente);
2. liberar la reserva en ms-inventario (`DELETE …/reservas/{id}`, idempotente).

Se muestran los **dos** puntos donde puede fallar a la mitad y qué estado deja cada uno (`A04` regla 3).

## A. Falla el primer paso: el pago no se pudo anular

```mermaid
sequenceDiagram
    autonumber
    actor A as ana.cliente
    participant B as bff-web
    participant P as ms-pedidos
    participant PA as ms-pagos (caído)
    participant I as ms-inventario

    A->>B: PUT /bff/v1/compras/p-1/cancelacion · Bearer (pedidos:cancelar)
    B->>P: PUT /api/v1/pedidos/p-1/cancelacion · Bearer
    Note over P: valida pedidos:cancelar · pedido CONFIRMADO
    loop reintento con jitter (red o lectura agotada)
        P-xPA: PUT /api/v1/autorizaciones/a-7/anulacion · Bearer (pagos:anular)
    end
    Note over P: no se anuló el pago → NO se toca la reserva<br/>el pedido SIGUE CONFIRMADO (nada quedó a medias)
    P-->>B: 503 {detail "ms-pagos no disponible"}
    B-->>A: 503 · el cliente puede reintentar (PUT es idempotente)
```

## B. Falla el segundo paso: el pago se anuló pero la reserva no se liberó

```mermaid
sequenceDiagram
    autonumber
    actor A as ana.cliente
    participant B as bff-web
    participant P as ms-pedidos
    participant PA as ms-pagos
    participant I as ms-inventario (caído)

    A->>B: PUT /bff/v1/compras/p-1/cancelacion · Bearer
    B->>P: PUT /api/v1/pedidos/p-1/cancelacion · Bearer
    P->>PA: PUT /api/v1/autorizaciones/a-7/anulacion · Bearer (pagos:anular)
    Note over PA: AUTORIZADA → ANULADA · evento ANULADA (sub = ana.cliente)
    PA-->>P: 200 {estado ANULADA}
    loop reintento con jitter
        P-xI: DELETE /api/v1/existencias/CAF-001/reservas/r-9 · Bearer (inventario:reservar)
    end
    rect rgb(255, 235, 230)
        Note over P: el dinero ya se devolvió: el pedido NO puede volver a CONFIRMADO<br/>queda CANCELADO con compensacion_pendiente=true<br/>registro nivel ERROR (con request_id y trace_id) + métrica
    end
    P-->>B: 200 {estado CANCELADO, compensacion_pendiente: true}
    B-->>A: 200 «Tu pedido fue cancelado»
    Note over P,I: más tarde, un proceso (o el operador) repite el DELETE pendiente:<br/>es idempotente, así que repetirlo es seguro
```

## Por qué el orden es pago primero y reserva después

| Si se hiciera al revés (reserva → pago) | Con el orden elegido (pago → reserva) |
|---|---|
| Falla el pago tras liberar la reserva: el cliente **sigue cobrado** y el stock ya se vendió a otro | Falla la reserva tras anular el pago: el cliente **no paga** y solo quedan unidades apartadas de más, que se liberan después |
| El error le cuesta dinero al cliente | El error le cuesta, por un rato, unidades al inventario |

Se elige el orden cuyo fallo intermedio es **más barato y reversible** para el cliente. La anulación es idempotente en ms-pagos (verificado: `servicios/ms-pagos/tests/test_crud_p2.py::test_eventos_registran_autorizacion_y_una_sola_anulacion`), por eso los reintentos no generan dos eventos.
