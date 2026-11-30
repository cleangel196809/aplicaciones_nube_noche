# C4 · Nivel 2 · Contenedores (v2, Parcial 2)

**Pregunta que responde:** ¿en qué piezas desplegables se divide MercadoAndino, qué tecnología usa cada una, dónde guarda sus datos y cómo se comunican?
**Audiencia:** desarrollo, operaciones y revisión de arquitectura.

**Cambios frente a la v1:** entrada única por **Traefik :8000**; **Keycloak :8090** emite y publica las claves; **una base por servicio** (SQLite en local, PostgreSQL compartido por las tres réplicas de inventario); **pila de observabilidad** (Collector, Tempo, Loki, Prometheus, Grafana). Los puertos internos de los servicios dejan de publicarse en el host.

```mermaid
flowchart TB
    cliente(["👤 Cliente / operador<br/>(navegador o app)"])

    subgraph perimetro["Perímetro"]
        traefik{{"<b>Traefik</b> :8000<br/><b>Perimetral</b> · única entrada publicada<br/>PathPrefix → servicio · límite de tasa (429)<br/>cabeceras de seguridad · tamaño máximo de cuerpo"}}
    end

    subgraph negocio["Servicios de negocio · FastAPI · validan el JWT (RS256) por sí mismos"]
        direction TB
        bff["<b>bff-web</b> :8080 · <b>API</b><br/>Compras para el móvil, caché del catálogo (TTL)<br/>Sin datos de dominio"]
        pedidos["<b>ms-pedidos</b> :8003 · <b>Compuesto</b><br/>Saga de compra y de cancelación"]
        catalogo["<b>ms-catalogo</b> :8001 · <b>Core</b><br/>Productos (borrado lógico)"]
        inventario["<b>ms-inventario</b> ×3 · <b>Core</b><br/>:8002 · :8012 · :8022<br/>Existencias, reservas y ajustes"]
        pagos["<b>ms-pagos</b> :8004 · <b>Core con llamadas salientes</b><br/>Autorizaciones, anulaciones y su auditoría"]
        confiab["<b>ms-confiabilidad</b> :8005 · <b>Core</b><br/>Escenarios de disponibilidad y SLO"]
    end

    subgraph datos["Una base por servicio (ADR-004)"]
        direction LR
        bd_ped[("pedidos.db<br/>pedidos + claves idempotencia")]
        bd_cat[("catalogo.db<br/>productos")]
        bd_inv[("PostgreSQL<br/>existencias, reservas, ajustes<br/>compartida por las 3 réplicas")]
        bd_pag[("pagos.db<br/>autorizaciones, eventos,<br/>claves idempotencia")]
        bd_conf[("confiabilidad.db<br/>escenarios")]
    end

    subgraph plataforma["Plataforma"]
        keycloak["<b>Keycloak</b> :8090<br/>realm mercadoandino · JWKS"]
        consul{{"<b>Consul</b> :8500<br/>Registro con check de readiness"}}
    end

    subgraph obs["Observabilidad (ADR-007)"]
        direction LR
        collector["<b>OTel Collector</b> :4317"]
        tempo["Tempo<br/>trazas"]
        loki["Loki<br/>registros"]
        prom["Prometheus<br/>métricas /metrics"]
        grafana["<b>Grafana</b> :3000"]
    end

    cliente -->|"HTTPS · Authorization: Bearer"| traefik
    traefik -->|"/bff/v1/*"| bff
    traefik -->|"/api/v1/* (operadores)"| catalogo & inventario & pagos & confiab

    bff -->|"POST/PUT /api/v1/pedidos… (reenvía token y X-Request-Id)"| pedidos
    bff -->|"GET /api/v1/productos (público, en caché)"| catalogo
    bff -->|"GET /api/v1/existencias/{sku} (token)"| inventario
    pedidos -->|"GET producto (token)"| catalogo
    pedidos -->|"POST/DELETE reservas (token: inventario:reservar)"| inventario
    pedidos -->|"POST autorizaciones · PUT anulacion (token: pagos:*)"| pagos
    pagos -->|"GET /api/v1/productos/{sku} (público)"| catalogo
    pagos -->|"GET /api/v1/existencias/{sku} (token: inventario:leer)<br/>reintento + cortocircuito (ADR-006)"| inventario

    pedidos --> bd_ped
    catalogo --> bd_cat
    inventario --> bd_inv
    pagos --> bd_pag
    confiab --> bd_conf

    negocio -.->|"descargan la clave pública (JWKS, caché 300 s)"| keycloak
    negocio -.->|"registro con /health/ready"| consul
    negocio -.->|"OTLP: trazas"| collector
    collector --> tempo & loki
    prom -.->|"scrape /metrics"| negocio
    tempo & loki & prom --> grafana

    classDef api fill:#2e7d32,stroke:#1b5e20,color:#fff
    classDef compuesto fill:#ef6c00,stroke:#b54d00,color:#fff
    classDef core fill:#1168bd,stroke:#0b4884,color:#fff
    classDef infra fill:#6a1b9a,stroke:#4a126b,color:#fff
    classDef perim fill:#c62828,stroke:#8e0000,color:#fff
    classDef bd fill:#e3f2fd,stroke:#1168bd,color:#0b2f55
    classDef o11y fill:#fff8e1,stroke:#c79a00,color:#000
    classDef persona fill:#08427b,stroke:#052e56,color:#fff
    class bff api
    class pedidos compuesto
    class catalogo,inventario,pagos,confiab core
    class keycloak,consul infra
    class traefik perim
    class bd_ped,bd_cat,bd_inv,bd_pag,bd_conf bd
    class collector,tempo,loki,prom,grafana o11y
    class cliente persona
```

**Leyenda:** 🟥 perimetral · 🟩 API · 🟧 compuesto · 🟦 core · 🟪 plataforma · amarillo = observabilidad · celeste = bases de datos.

## Tabla de contenedores

| Contenedor | Puerto | Tipo | Base propia | Ámbitos que exige | Llama a |
|---|---|---|---|---|---|
| Traefik | 8000 (único publicado) | Perimetral | — | — (enruta; no autoriza) | todos por PathPrefix |
| `bff-web` | 8080 | API | — (caché en memoria) | `pedidos:*` | ms-pedidos, ms-catalogo, ms-inventario |
| `ms-pedidos` | 8003 | Compuesto | `pedidos.db` | `pedidos:crear/leer/cancelar` | ms-catalogo, ms-inventario, ms-pagos |
| `ms-catalogo` | 8001 | Core | `catalogo.db` | `catalogo:escribir/eliminar` (GET público) | — |
| `ms-inventario` ×3 | 8002 · 8012 · 8022 | Core | PostgreSQL compartido | `inventario:leer/reservar/ajustar` | — |
| `ms-pagos` | 8004 | Core con llamadas salientes | `pagos.db` | `pagos:autorizar/leer/anular` | ms-catalogo, ms-inventario |
| `ms-confiabilidad` | 8005 | Core | `confiabilidad.db` | `confiabilidad:leer/escribir` | — |
| Keycloak | 8090 | Plataforma | interna | — | — |
| Consul | 8500 | Plataforma | interna | — | — |
| Collector · Tempo · Loki · Prometheus · Grafana | 4317 · — · — · — · 3000 | Observabilidad | propias | — | — |

## Reglas que el diagrama hace visibles

- **Una base por servicio** ([ADR-004](../adr/ADR-004-base-por-servicio.md)): ninguna flecha va de un servicio a la base de otro. Las tres réplicas de inventario comparten **una** base porque son el **mismo** servicio.
- **El token viaja con la petición:** ms-pedidos y ms-pagos reenvían el token del usuario a inventario (exige `inventario:leer` / `inventario:reservar`). Catálogo es público para lectura, así que ms-pagos no le reenvía el token.
- **Traefik no reemplaza la validación:** limita la tasa y enruta; cada servicio verifica firma, emisor, audiencia y ámbito.
- **Observabilidad push + pull:** las trazas se **empujan** al Collector por OTLP; Prometheus **lee** `/metrics` de cada servicio.
