# C4 · Despliegue en Kubernetes (v3, Proyecto final)

**Pregunta que responde:** ¿en qué nodos, namespaces, Deployments y Services corre cada contenedor del nivel 2, y por dónde entra el tráfico?
**Audiencia:** operaciones, revisión de arquitectura, quien depura el clúster.

El nivel 2 ([`C4-2-contenedores.md`](C4-2-contenedores.md)) no cambia: lo que cambia es **dónde y cómo corre**. Cada contenedor es una imagen `mercadoandino/<servicio>:1.0.0` (local) o `ghcr.io/<dueño>/<servicio>:<sha>` (CI), y el sistema es un conjunto de manifiestos aplicado a kind ([ADR-009](../adr/ADR-009-kubernetes-kind-manifiestos.md)).

```mermaid
flowchart TB
    cliente(["👤 App móvil / web"])
    subgraph kind["Clúster kind «andino» · Kubernetes 1.36 · 1 nodo"]
      subgraph ns["namespace mercadoandino"]
        traefik["<b>Traefik</b> · Ingress/HTTPRoute<br/>único acceso externo · límite de tasa 429<br/>(A09)"]
        subgraph canal["Canal"]
          bff["Deployment <b>bff-web</b> ×3<br/>Service bff-web:80 → 8080"]
        end
        subgraph negocio["Negocio (Deployments ×3 · Service ClusterIP :80)"]
          ped["<b>ms-pedidos</b> → 8003"]
          cat["<b>ms-catalogo</b> → 8001"]
          inv["<b>ms-inventario</b> → 8002"]
          pag["<b>ms-pagos</b> → 8004<br/>PDB minAvailable 2"]
          conf["<b>ms-confiabilidad</b> → 8005"]
        end
        subgraph datos["Datos (StatefulSet + PVC, una base por servicio)"]
          dbinv[("inventario-db<br/>PostgreSQL")]
          dbpag[("pagos-db<br/>PostgreSQL")]
          dbotros[("bases de catálogo,<br/>pedidos y confiabilidad")]
        end
        subgraph plat["Plataforma"]
          kc["<b>Keycloak</b> + realm<br/>JWKS (A08)"]
          cfg["ConfigMap &lt;svc&gt;-config<br/>Secret &lt;svc&gt;-secret (A07)"]
        end
        subgraph obs["Observabilidad (A12)"]
          otel["otel-collector"] --> tempo["Tempo"] & loki["Loki"] & prom["Prometheus"]
          graf["Grafana"]
        end
      end
    end
    cliente -->|HTTPS| traefik --> bff
    traefik --> ped & cat
    bff --> ped & cat & inv
    ped --> cat & inv & pag
    pag --> cat & inv
    inv --> dbinv
    pag --> dbpag
    cat & ped & conf --> dbotros
    bff & ped & cat & inv & pag & conf -. JWKS .-> kc
    cfg -. envFrom .-> pag
    pag -. OTLP .-> otel
    prom -. /metrics .-> pag
    tempo & loki & prom --> graf

    classDef api fill:#d4f4dd,stroke:#2e7d32
    classDef comp fill:#ffe0b2,stroke:#ef6c00
    classDef core fill:#d6e6ff,stroke:#1565c0
    classDef perim fill:#ffd6d6,stroke:#c62828
    classDef plat fill:#ead6ff,stroke:#6a1b9a
    classDef db fill:#e0f7fa,stroke:#00838f
    classDef obs fill:#fff9c4,stroke:#f9a825
    class bff api
    class ped comp
    class cat,inv,pag,conf core
    class traefik perim
    class kc,cfg plat
    class dbinv,dbpag,dbotros db
    class otel,tempo,loki,prom,graf obs
```

## Qué hay en cada Deployment de servicio

Contrato de despliegue §7, verificado en `servicios/ms-pagos/k8s/deployment.yaml`:

| Elemento | Valor | Por qué |
|---|---|---|
| Réplicas | 3, `RollingUpdate` con `maxUnavailable: 0`, `maxSurge: 1` | Cero cortes en la actualización ([ADR-012](../adr/ADR-012-rollingupdate.md)) |
| Sondas | `startup` y `liveness` en `/health/live`; `readiness` en `/health/ready` | Una base caída saca pods del Service sin reiniciarlos ([ADR-011](../adr/ADR-011-sondas-liveness-readiness.md)) |
| Recursos | requests 100m / 128Mi · limits 500m / 256Mi | Sin requests el pod es BestEffort y el HPA no puede calcular el % de CPU |
| Usuario | UID 10001, `runAsNonRoot`, `readOnlyRootFilesystem`, `drop: [ALL]` | [ADR-010](../adr/ADR-010-imagen-multietapa-no-root.md) y modelo de amenazas ([SEGURIDAD §5](../../SEGURIDAD.md)) |
| Configuración | `envFrom` de `ConfigMap` y `Secret` | La misma imagen en dev y prod (factor III) |
| Apagado | `terminationGracePeriodSeconds: 30`, `preStop` 5 s | El pago en curso termina antes del `SIGKILL` |

## Diferencias con lo implementado (revisión de coherencia)

| Diagrama | Implementación al 6 de diciembre | Estado |
|---|---|---|
| Traefik como única entrada | Pendiente de A09 en `main`; ms-pagos se prueba dentro del clúster por su Service | 🟡 objetivo |
| Keycloak como emisor | En la prueba aislada de ms-pagos lo reemplaza `emisor-pruebas` (mismo RS256 + JWKS); el código no cambia, solo `PAGOS_JWKS_URL` | 🟡 doble de prueba documentado |
| `pagos-db` PostgreSQL | ✅ `servicios/ms-pagos/k8s/base-datos.yaml` (StatefulSet + PVC) | ✅ |
| Pila de observabilidad | Pendiente de A12; el SLI se calcula desde el `/metrics` de cada réplica con la fórmula de PromQL | 🟡 objetivo |
