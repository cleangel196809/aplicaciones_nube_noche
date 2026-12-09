# UML · Secuencia · Compra con token propagado

`ana.cliente` compra 2 unidades de `CAF-001` desde la app. El token emitido por Keycloak **viaja con la petición** de servicio en servicio: cada uno lo valida por su cuenta (confianza cero) y decide con los ámbitos del usuario, no con los propios ([ADR-005](../adr/ADR-005-jwt-rs256-jwks.md)). `X-Request-Id` nace en el BFF y une los registros; `traceparent` une los tramos en una sola traza ([ADR-007](../adr/ADR-007-opentelemetry.md)).

```mermaid
sequenceDiagram
    autonumber
    actor A as ana.cliente (app)
    participant K as Keycloak :8090
    participant T as Traefik :8000
    participant B as bff-web :8080
    participant P as ms-pedidos :8003
    participant C as ms-catalogo :8001
    participant I as ms-inventario (réplica)
    participant PA as ms-pagos :8004

    A->>K: POST /realms/mercadoandino/protocol/openid-connect/token
    K-->>A: access_token (RS256, aud=mercadoandino-api, scope="pedidos:crear inventario:reservar pagos:autorizar …")
    A->>T: POST /bff/v1/compras · Authorization: Bearer · Idempotency-Key: k-1
    Note over T: límite de tasa OK (si no: 429 sin llegar al servicio)
    T->>B: misma petición
    Note over B: valida el token por sí mismo (firma con JWKS en caché, exp, iss, aud) y pedidos:crear<br/>crea X-Request-Id = r-77 y abre el tramo bff.compra
    B->>P: POST /api/v1/pedidos · Bearer (el mismo) · Idempotency-Key: k-1 · X-Request-Id: r-77 · traceparent
    Note over P: valida token + pedidos:crear · creado_por = sub · tramo raíz pedidos.saga
    par T1 y T1' (asyncio.gather)
        P->>C: GET /api/v1/productos/CAF-001 · Bearer
        C-->>P: 200 {precio 38500.00}
    and
        P->>I: POST /api/v1/existencias/CAF-001/reservas · Bearer (inventario:reservar)
        I-->>P: 201 {reserva_id r-9}
    end
    P->>PA: POST /api/v1/autorizaciones {…, reserva_id r-9} · Bearer (pagos:autorizar) · Idempotency-Key
    Note over PA: valida token + pagos:autorizar · tramo pagos.autorizar<br/>con reserva_id solo consulta el precio
    PA->>C: GET /api/v1/productos/CAF-001 (público, sin token)
    C-->>PA: 200 {precio}
    Note over PA: total 77000.00 ≤ máximo · guarda autorización + evento AUTORIZADA (sub = ana.cliente)
    PA-->>P: 201 {autorizacion_id a-7, estado AUTORIZADA}
    Note over P: guarda CONFIRMADO + clave k-1 · pedidos_creados_total{resultado="confirmado"}
    P-->>B: 201 {pedido_id, total, estado CONFIRMADO, reserva_id, autorizacion_id}
    B-->>T: 201 {pedido_id, total, estado, mensaje} (oculta reserva_id y autorizacion_id)
    T-->>A: 201 · X-Request-Id: r-77
```

## Qué demuestra

| Elemento | Dónde se ve |
|---|---|
| Token propagado, no reemplazado | Pasos 5, 7, 9 y 11 llevan el mismo `Bearer`; cada servicio exige **su** ámbito |
| Catálogo público | Paso 14: ms-pagos no reenvía el token a catálogo (lectura pública, `CONVENCIONES-P2 §1`) |
| Auditoría con identidad | `creado_por` y el evento `AUTORIZADA` guardan el `sub` del token, nunca un campo del cuerpo |
| Una traza de punta a punta | `traceparent` en cada salto: en Tempo se ven bff-web → ms-pedidos → catálogo, inventario y pagos |
| Idempotencia de extremo a extremo | `Idempotency-Key: k-1` llega intacta hasta ms-pedidos y ms-pagos |
