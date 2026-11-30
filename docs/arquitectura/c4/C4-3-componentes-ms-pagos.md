# C4 · Nivel 3 · Componentes de `ms-pagos` (v2, Parcial 2)

**Pregunta que responde:** ¿cómo está organizado por dentro un servicio con seguridad, persistencia, resiliencia y observabilidad, y por dónde pasa cada petición?
**Audiencia:** quien programa o revisa `ms-pagos` (A03).

Se eligió `ms-pagos` para la v2 porque su código ya está terminado: cada caja corresponde a un archivo real de `servicios/ms-pagos/app/` y se puede contrastar uno a uno (revisión cruzada). El nivel 3 de `ms-pedidos` de la v1 sigue vigente en [`../C4-3-componentes-ms-pedidos.md`](../C4-3-componentes-ms-pedidos.md).

```mermaid
flowchart TB
    llamador(["ms-pedidos / operador<br/>Authorization: Bearer · Idempotency-Key · X-Request-Id"])

    subgraph ms_pagos["Contenedor ms-pagos :8004"]
        direction TB
        obs["<b>observabilidad.py</b><br/>X-Request-Id · registros JSON con trace_id<br/>censura de tokens y tarjetas · trazas OTel"]
        main["<b>main.py</b><br/>lifespan: un httpx.AsyncClient, breakers, mamparo,<br/>motor SQL, registro en Consul · traduce excepciones → HTTP"]
        rutas["<b>rutas/autorizaciones.py · rutas/salud.py</b><br/>POST · GET lista · GET id · GET eventos · PUT anulacion<br/>DELETE → 405 · /health/live · /health/ready · /metrics"]
        deps["<b>dependencias.py</b><br/>requiere_ambito(pagos:autorizar|leer|anular)<br/>mamparo · arma el caso de uso"]
        seg["<b>seguridad.py</b><br/>verifica JWT: RS256 fijo, exp, iss, aud<br/>clave del JWKS en caché 300 s"]
        servicio["<b>servicios/autorizaciones.py</b><br/>Caso de uso: idempotencia, gather, 409/402<br/>tramo pagos.autorizar + 3 métricas · sin FastAPI"]
        dominio["<b>dominio.py · errores.py</b><br/>Autorizacion, Evento (sub, fecha)<br/>excepciones de dominio"]
        subgraph repos["repositorios/"]
            base["<b>base.py</b> · Protocol"]
            sql["<b>sql.py</b> · SQLModel<br/>autorizaciones · eventos · claves"]
            mem["<b>memoria.py</b> (pruebas)"]
        end
        subgraph clientes["clientes/"]
            cbase["<b>base.py</b> · Dependencia<br/>traduce fallos → 403/502/503/504"]
            ccat["<b>catalogo.py</b>"]
            cinv["<b>inventario.py</b><br/>reenvía el token"]
        end
        resil["<b>resiliencia.py</b><br/>tenacity (reintento + jitter, solo GET)<br/>pybreaker por dependencia · Mamparo"]
        consulreg["<b>registro_consul.py</b><br/>check = /health/ready"]
    end

    keycloak(["Keycloak :8090 (JWKS)"])
    bd[("pagos.db")]
    catalogo(["ms-catalogo :8001"])
    inventario(["ms-inventario ×3"])
    consul{{"Consul :8500"}}
    collector(["OTel Collector :4317"])

    llamador --> obs --> rutas
    main -.->|"monta"| rutas
    rutas -->|"Depends"| deps
    deps -->|"valida"| seg
    seg -.->|"clave pública"| keycloak
    rutas -->|"invoca (con sub del token)"| servicio
    servicio --> dominio
    servicio -->|"Protocol"| base
    sql -.->|"implementa"| base
    mem -.->|"implementa"| base
    sql --> bd
    servicio -->|"precio / disponible (gather)"| ccat & cinv
    ccat & cinv --> cbase
    cbase -->|"cada GET pasa por"| resil
    resil -->|"GET /api/v1/productos/{sku}"| catalogo
    resil -->|"GET /api/v1/existencias/{sku} + Bearer"| inventario
    main --> consulreg -->|"PUT /v1/agent/service/register"| consul
    obs -.->|"OTLP (BatchSpanProcessor)"| collector

    classDef nucleo fill:#1168bd,stroke:#0b4884,color:#fff
    classDef comp fill:#85bbf0,stroke:#5d82a8,color:#000
    classDef seguridad fill:#ce93d8,stroke:#6a1b9a,color:#000
    classDef ext fill:#999,stroke:#6b6b6b,color:#fff
    class servicio nucleo
    class main,rutas,base,sql,mem,cbase,ccat,cinv,resil,consulreg,dominio,obs comp
    class deps,seg seguridad
    class llamador,keycloak,catalogo,inventario,consul,collector,bd ext
```

**Leyenda:** azul oscuro = caso de uso · azul claro = soporte · lila = seguridad · gris = externo.

## Recorrido de un `POST /api/v1/autorizaciones`

| Paso | Componente | Qué pasa | Si falla |
|---|---|---|---|
| 1 | `observabilidad.py` | Toma o crea `X-Request-Id`; el tramo del servidor ya existe, el registro lleva `trace_id` | — |
| 2 | `dependencias.py` + `seguridad.py` | Verifica el token y que tenga `pagos:autorizar` | 401 / 403 |
| 3 | `dependencias.py` | Entra al mamparo (máx. 20 a la vez) | 503 + Retry-After |
| 4 | `servicios/autorizaciones.py` | Abre `pagos.autorizar`; si la clave existe, devuelve la misma autorización | — |
| 5 | `clientes/` + `resiliencia.py` | Precio ∥ disponible; reintento ante red; circuito por dependencia | 503 (circuito abierto en < 1 s) / 504 |
| 6 | `servicios/autorizaciones.py` | Reglas 409 / 402; guarda autorización + evento (sub) + clave | 409 / 402 |
| 7 | `metricas.py` | `pagos_autorizaciones_total{resultado}`, duración, en curso | — |

## Correspondencia con el código

Todas las cajas existen en la rama `feat/p2-A03-ms-pagos` y las pruebas que las respaldan están en `servicios/ms-pagos/tests/` (78 pruebas). `grep -r fastapi app/servicios/` devuelve vacío.
