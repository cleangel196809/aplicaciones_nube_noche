# UML · Secuencia · Apertura del circuito de inventario

Visto desde **ms-pagos**, que tiene un cortocircuito por dependencia ([ADR-006](../adr/ADR-006-resiliencia.md)). Configuración de la evidencia real: `PAGOS_BREAKER_FALLOS=3`, `PAGOS_BREAKER_RESET_SEGUNDOS=10`, `PAGOS_REINTENTOS_MAX=3`. Los tiempos son los **medidos** (README de ms-pagos).

```mermaid
sequenceDiagram
    autonumber
    participant X as ms-pedidos / operador
    participant PA as ms-pagos
    participant BR as breaker ms-inventario
    participant I as ms-inventario (apagado)
    participant C as ms-catalogo

    Note over BR: CERRADO (0 fallos)
    X->>PA: POST /api/v1/autorizaciones (1.ª)
    PA->>BR: ¿puedo llamar?
    BR-->>PA: sí
    loop hasta 3 intentos · espera exponencial + jitter · presupuesto 3 s
        PA-xI: GET /api/v1/existencias/CAF-001
    end
    PA->>BR: fallo 1 de 3
    PA-->>X: 503 «ms-inventario no disponible» · Retry-After: 5 · 0,87 s
    X->>PA: POST (2.ª)
    PA-xI: (3 intentos)
    PA->>BR: fallo 2 de 3
    PA-->>X: 503 · 0,91 s
    X->>PA: POST (3.ª)
    PA-xI: (3 intentos)
    PA->>BR: fallo 3 de 3 = BREAKER_FALLOS
    Note over BR: ABIERTO durante 10 s
    PA-->>X: 503 «ms-inventario no disponible (circuito abierto)» · Retry-After: 10 · 0,78 s

    X->>PA: POST (4.ª)
    PA->>BR: ¿puedo llamar?
    BR-->>PA: NO (abierto)
    Note over PA,I: no se toca la red
    PA-->>X: 503 «… (circuito abierto)» · Retry-After: 10 · 0,004 s

    X->>PA: POST con reserva_id (solo necesita catálogo)
    PA->>C: GET /api/v1/productos/CAF-001
    C-->>PA: 200
    PA-->>X: 201 · el circuito es POR DEPENDENCIA: catálogo sigue funcionando

    Note over I: se reenciende ms-inventario
    Note over BR: pasan 10 s → SEMIABIERTO (deja pasar una petición de prueba)
    X->>PA: POST (5.ª)
    PA->>I: GET /api/v1/existencias/CAF-001
    I-->>PA: 200 {disponible}
    PA->>BR: éxito
    Note over BR: CERRADO de nuevo
    PA-->>X: 201 · 0,02 s
```

## Qué cuenta como fallo

| Respuesta de inventario | ¿Se reintenta? | ¿Cuenta para el circuito? | Por qué |
|---|---|---|---|
| Conexión rechazada / sin DNS / timeout | Sí (hasta `REINTENTOS_MAX`) | Sí | Falla técnica, puede ser transitoria |
| 5xx | No | Sí | El servicio respondió: reintentar en seguida empeora la carga |
| 404 / 409 / 401 / 403 | No | **No** | Es una respuesta del negocio o de permisos: un SKU inexistente no debe «abrir» inventario |

Pruebas que lo verifican: `servicios/ms-pagos/tests/test_resiliencia_p2.py` (circuito abierto en < 1 s sin red, 404 no abre, circuito por dependencia, cierre tras el reset).
