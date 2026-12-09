# UML · Despliegue del compose (v2, Parcial 2)

Un solo nodo (equipo anfitrión con Docker) que levanta la plataforma con:

```bash
docker compose -f docker-compose.yml -f compose.obs.yaml up -d
```

`docker-compose.yml` trae el perímetro, la identidad, el registro y los servicios; `compose.obs.yaml` añade la pila de observabilidad. **Solo se publican en el host** el perímetro y las consolas de apoyo (A09 regla 3).

```mermaid
flowchart TB
    navegador(["«device» Navegador / app móvil"])

    subgraph host["«device» Equipo anfitrión · Docker Engine + Compose"]
        direction TB
        subgraph publicados["Puertos publicados en el host"]
            direction LR
            p8000["8000 → Traefik"]
            p8090["8090 → Keycloak"]
            p8500["8500 → Consul UI"]
            p3000["3000 → Grafana"]
        end

        subgraph red["«network» red interna de Compose (DNS por nombre de contenedor)"]
            direction TB
            traefik{{"«container» traefik<br/>enrutamiento por PathPrefix · límite de tasa · cabeceras"}}
            keycloak["«container» keycloak<br/>realm importado (realm-mercadoandino.json)"]
            consul{{"«container» consul · agent -dev"}}

            bff["«container» bff-web :8080"]
            pedidos["«container» ms-pedidos :8003<br/>vol: pedidos-data"]
            catalogo["«container» ms-catalogo :8001<br/>vol: catalogo-data"]
            inv1["«container» ms-inventario-1 :8002 · peso 3"]
            inv2["«container» ms-inventario-2 :8012 · peso 2"]
            inv3["«container» ms-inventario-3 :8022 · peso 1"]
            pg[("«container» postgres<br/>base de inventario · vol: pg-data")]
            pagos["«container» ms-pagos :8004<br/>PUERTO_SERVICIO · PAGOS_URL_BD · vol: pagos-data"]
            confiab["«container» ms-confiabilidad :8005<br/>vol: confiab-data"]

            subgraph obs["compose.obs.yaml"]
                direction LR
                col["«container» otel-collector :4317"]
                tempo["«container» tempo"]
                loki["«container» loki"]
                prom["«container» prometheus"]
                graf["«container» grafana"]
            end
        end
        secretos[/"«artifact» .env (NO versionado)<br/>secretos de cliente de Keycloak, contraseña de PostgreSQL"/]
    end

    navegador --> p8000 --> traefik
    p8090 --> keycloak
    p3000 --> graf
    p8500 --> consul
    traefik --> bff & catalogo & inv1 & pagos & confiab
    bff --> pedidos
    pedidos --> catalogo & inv1 & inv2 & inv3 & pagos
    pagos --> catalogo & inv1
    inv1 & inv2 & inv3 --> pg
    bff & pedidos & catalogo & inv1 & pagos & confiab -.->|"JWKS"| keycloak
    bff & pedidos & catalogo & inv1 & inv2 & inv3 & pagos & confiab -.->|"registro + /health/ready"| consul
    bff & pedidos & catalogo & inv1 & pagos & confiab -.->|"OTLP"| col
    col --> tempo & loki
    prom -.->|"scrape /metrics"| pagos
    tempo & loki & prom --> graf
    secretos -.->|"variables de entorno"| red

    classDef perim fill:#c62828,stroke:#8e0000,color:#fff
    classDef api fill:#2e7d32,stroke:#1b5e20,color:#fff
    classDef compuesto fill:#ef6c00,stroke:#b54d00,color:#fff
    classDef core fill:#1168bd,stroke:#0b4884,color:#fff
    classDef infra fill:#6a1b9a,stroke:#4a126b,color:#fff
    classDef o11y fill:#fff8e1,stroke:#c79a00,color:#000
    classDef art fill:#fffde7,stroke:#c79a00,color:#000
    class traefik perim
    class bff api
    class pedidos compuesto
    class catalogo,inv1,inv2,inv3,pagos,confiab core
    class keycloak,consul,pg infra
    class col,tempo,loki,prom,graf o11y
    class secretos art
```

## Decisiones visibles en el despliegue

| Decisión | Por qué |
|---|---|
| Solo 8000, 8090, 8500 y 3000 publicados | Toda petición de negocio pasa por el perímetro: límite de tasa y cabeceras de seguridad para todos (OWASP API4, API8) |
| Volumen por servicio (`pagos-data`, …) | La base SQLite sobrevive a `docker compose down/up`; sin volumen, la idempotencia «persistente» se perdería al recrear el contenedor |
| Un PostgreSQL para las 3 réplicas de inventario | Son el mismo servicio: deben ver las mismas existencias y reservar de forma atómica (A02 regla 3-4) |
| `HOST_ANUNCIADO` = nombre del contenedor | Dentro de un contenedor, `localhost` es él mismo |
| Secretos solo en `.env` | Ningún secreto de cliente ni contraseña de base entra a Git (`CONVENCIONES-P2`, regla de penalización) |
| Keycloak con realm importado | El realm es reproducible: los mismos usuarios, clientes y ámbitos en cada máquina |

> Este diagrama describe el compose **objetivo** del Parcial 2 (fichas A08, A09 y A12). Al 28 de noviembre, el `docker-compose.yml` de `main` solo levanta Consul y ms-catalogo: ver la divergencia R1 en [`revision-cruzada-p2.md`](../revision-cruzada-p2.md).
