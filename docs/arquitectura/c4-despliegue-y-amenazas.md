# Arquitectura de MercadoAndino v3 · C4 y modelo de amenazas

> Versión de integración, escrita por A10 con el sistema desplegado en kind (5 de diciembre de 2026).
> Describe lo que corre HOY: ms-confiabilidad real y simuladores con el mismo contrato para los
> servicios que aún no llegan ([ADR-0004](../adr/0004-simuladores-para-lo-que-falta.md)). Va en un
> archivo aparte para no chocar con el trabajo de A11 (`docs/arquitectura/README.md`, en su PR), que
> trae el nivel de componentes, el UML de los casos de uso críticos y los SLO.

Los diagramas son código Mermaid: GitHub los dibuja y cambian en el mismo Pull Request que el
sistema. Las etiquetas siguen la notación C4: nombre, `[tipo · tecnología]` y responsabilidad.

## 1. Contexto (C4 nivel 1)

```mermaid
flowchart TB
    comprador["Comprador<br/>[Persona]<br/>consulta el catálogo y compra"]
    operadora["Operadora<br/>[Persona]<br/>administra inventario y calcula disponibilidad"]
    sistema["MercadoAndino<br/>[Sistema de software]<br/>catálogo, inventario, pedidos, pagos y confiabilidad"]
    idp["Proveedor de identidad<br/>[Sistema externo · Keycloak, OIDC]<br/>emite tokens RS256"]
    ci["GitHub Actions y ghcr.io<br/>[Sistema externo]<br/>prueba, escanea y publica las imágenes por SHA"]
    comprador -->|"HTTP + JSON con token Bearer"| sistema
    operadora -->|"HTTP + JSON con token Bearer"| sistema
    comprador -->|"pide su token"| idp
    operadora -->|"pide su token"| idp
    sistema -->|"valida firmas con el JWKS; pide tokens de servicio"| idp
    ci -->|"imágenes probadas y escaneadas"| sistema
```

## 2. Contenedores (C4 nivel 2)

```mermaid
flowchart LR
    cliente["Navegador, app o Locust"] -->|"HTTP · 127.0.0.1:8080"| traefik
    subgraph ns["MercadoAndino · namespace mercadoandino"]
        traefik["Traefik<br/>[perímetro · Ingress · v3.8]<br/>enruta por prefijo"]
        bff["bff-web<br/>[FastAPI · :8080]<br/>catálogo del canal, fichas y compras"]
        cat["ms-catalogo<br/>[FastAPI · :8001]<br/>productos y precios"]
        inv["ms-inventario<br/>[FastAPI · :8002]<br/>existencias y reservas"]
        ped["ms-pedidos<br/>[FastAPI · :8003]<br/>saga de la compra"]
        pag["ms-pagos<br/>[FastAPI · :8004]<br/>autorizaciones idempotentes"]
        conf["ms-confiabilidad<br/>[FastAPI · :8005]<br/>disponibilidad, MTBF y escenarios"]
        bd[("confiabilidad-bd<br/>[PostgreSQL]<br/>escenarios guardados")]
        kc["keycloak<br/>[emisor OIDC simulado · :8090]"]
        otel["otel-collector<br/>[OTLP gRPC :4317]"]
        tempo[("tempo<br/>[almacén de trazas]")]
    end
    traefik --> bff
    traefik --> cat
    traefik --> inv
    traefik --> ped
    traefik --> pag
    traefik --> conf
    traefik --> kc
    bff -->|"lee"| cat
    bff -->|"lee · circuito"| inv
    bff -->|"crea pedidos"| ped
    ped -->|"precio · circuito"| cat
    ped -->|"reserva y libera · circuito"| inv
    ped -->|"autoriza y anula · circuito"| pag
    pag -->|"consulta"| cat
    pag -->|"consulta"| inv
    conf -->|"SQL · circuito propio"| bd
    bff -.->|"token de servicio"| kc
    ped -.->|"token de servicio"| kc
    pag -.->|"token de servicio"| kc
    ns -.->|"trazas OTLP"| otel
    otel --> tempo
```

Todas las llamadas internas viajan con el token de servicio de quien llama
([ADR-0007](../adr/0007-tokens-de-servicio-con-client-credentials.md)) y propagan `traceparent`: una
compra deja una sola traza con bff-web, ms-pedidos, ms-catalogo, ms-inventario y ms-pagos.

## 3. Despliegue en Kubernetes (C4 nivel de despliegue)

```mermaid
flowchart TB
    subgraph host["Portátil del revisor o runner de GitHub Actions · Docker"]
        puerto["127.0.0.1:8080<br/>(solo local)"]
        locust["Locust 2.48<br/>[contenedor en la red kind]"]
        subgraph nodo["Nodo andino-control-plane · kind v0.33 · Kubernetes 1.36"]
            subgraph ks["namespace kube-system"]
                dns["CoreDNS"]
                ms["metrics-server<br/>(para el HPA)"]
            end
            subgraph ma["namespace mercadoandino · Pod Security «restricted»"]
                tr["Deployment traefik ×1<br/>Service NodePort 30080"]
                svc["6 Deployment ×3 réplicas<br/>RollingUpdate maxUnavailable 0 · 3 sondas<br/>requests 100m/128Mi · limits 500m/256Mi<br/>PDB minAvailable 2 · Service ClusterIP :80"]
                hpa["HPA ms-confiabilidad<br/>3 a 6 réplicas al 70 % de CPU"]
                sts["StatefulSet confiabilidad-bd ×1<br/>PVC · NetworkPolicy: solo ms-confiabilidad"]
                plat["keycloak ×1 · otel-collector ×1 · tempo ×1"]
                sec["Secrets por servicio<br/>generados al desplegar"]
            end
        end
    end
    puerto -->|"extraPortMappings"| tr
    locust -->|"andino-control-plane:30080"| tr
    tr --> svc
    hpa -.-> svc
    svc --> sts
    svc --> plat
    sec -.->|"envFrom"| svc
```

| Elemento | Dónde está definido | Decisión |
|---|---|---|
| Clúster de un nodo, perímetro solo en 127.0.0.1 | `k8s/kind.yaml` | [ADR-0002](../adr/0002-kind-un-nodo.md) |
| Namespace con Pod Security `restricted` | `k8s/namespace.yaml` | rechaza pods con root o privilegios |
| Traefik + Ingress | `k8s/plataforma/traefik.yaml`, `rutas.yaml` | [ADR-0005](../adr/0005-traefik-con-ingress-como-perimetro.md) |
| Simuladores: Deployment, Service, PDB, ConfigMap | `tests/simuladores/sistema/k8s/` | [ADR-0004](../adr/0004-simuladores-para-lo-que-falta.md), [ADR-0008](../adr/0008-sondas-sin-dependencias-ajenas.md) |
| ms-confiabilidad con su base, HPA y NetworkPolicy | `servicios/ms-confiabilidad/k8s/` | [ADR-0013](../adr/0013-base-de-datos-por-servicio.md), [ADR-0014](../adr/0014-hpa-confiabilidad.md) |
| Trazas: Collector y Tempo | `k8s/plataforma/otel-collector.yaml`, `tempo.yaml` | [ADR-0015](../adr/0015-muestreo-de-trazas-por-segundo.md) |
| Secretos | `scripts/crear_secretos.sh` (al desplegar) | [ADR-0009](../adr/0009-secretos-generados-al-desplegar.md) |

## 4. Modelo de amenazas del contenedor y de Kubernetes

Pregunta guía por cada superficie: ¿qué puede hacer alguien que ya está dentro de un contenedor, o
que controla una imagen o un secreto? Cada control apunta a dónde se ve o se prueba.

| # | Superficie | Amenaza | Control aplicado | Evidencia |
|---|---|---|---|---|
| T1 | **Usuario** del contenedor | Un atacante que logra ejecutar código queda como root y escapa o modifica el sistema | uid y gid 10001 en la imagen; `runAsNonRoot`, `allowPrivilegeEscalation: false`, `capabilities: drop ALL`, `seccompProfile: RuntimeDefault`, `readOnlyRootFilesystem: true` (solo `/tmp` escribible); el namespace es Pod Security `restricted` | `docker run --rm IMG id -u` → 10001 (verificación 3); un pod que pide uid 0 se rechaza al crearse: `violates PodSecurity "restricted:v1.36"` ([amenazas.txt](../evidencias/p3/amenazas.txt)) |
| T2 | **Secretos** | Una clave en el repo o en una capa de la imagen queda en el historial para siempre | Se generan al desplegar, un Secret por servicio con solo lo suyo, llegan por `envFrom`; nada en el Dockerfile | `docker history` sin `ENV` de secretos; verificador del docente en cada push ([ADR-0009](../adr/0009-secretos-generados-al-desplegar.md)) |
| T3 | **Secretos** | Un pod comprometido usa el token de su ServiceAccount para hablar con la API de Kubernetes | `automountServiceAccountToken: false` en todos los pods menos Traefik, que lo necesita para leer los Ingress; su rol solo tiene verbos de lectura (más actualizar el estado del Ingress) | `k8s/plataforma/traefik.yaml`; ver la primera fila de las amenazas abiertas |
| T4 | **Red** | Desde un pod comprometido se ataca la base de otro servicio | La base de ms-confiabilidad solo acepta a los pods de ms-confiabilidad (NetworkPolicy); los demás servicios exigen JWT RS256 con ámbito en cada llamada interna | Probado en kind: desde un pod de pedidos la conexión a `confiabilidad-bd:5432` se queda en `TimeoutError` y desde uno de confiabilidad conecta ([amenazas.txt](../evidencias/p3/amenazas.txt)); matriz 401/403 de `tests/seguridad/` |
| T5 | **Red** | Alguien de la red local entra al clúster | El nodo publica solo el NodePort de Traefik y solo en `127.0.0.1`; los servicios son ClusterIP | `k8s/kind.yaml` (`listenAddress: 127.0.0.1`) |
| T6 | **Imágenes** | Una imagen con CVE conocidas o distinta de la probada llega al clúster | Bases con versión fija, multietapa (sin compiladores ni pip en ejecución), trivy CRITICAL/HIGH en la CI, publicación por SHA, nunca `latest` | trivy en cero en las siete imágenes; etapa «imágenes» de la tubería ([ADR-0010](../adr/0010-etiquetas-por-sha-nunca-latest.md)) |
| T7 | **Recursos** | Un pod se come la CPU o la memoria del nodo y tumba a los demás | requests y limits en TODOS los contenedores; en ms-confiabilidad además HPA y mamparo (20 escrituras simultáneas, luego 503 con `Retry-After`) | `kubectl describe` de cada Deployment; carga oficial de 200 usuarios sin fallas |
| T8 | **Perímetro** | Peticiones sin token o con tokens forjados (`alg=none`, HS256, otro emisor) | Validación RS256 con `iss`, `aud`, `exp` y ámbito; 401 con `WWW-Authenticate`, 403 sin ámbito | verificación 6; `tests/seguridad/test_matriz.py` |

**Amenazas que quedan abiertas (y por qué):**

| Abierta | Por qué no se cerró | Qué haría falta |
|---|---|---|
| Traefik puede leer los Secret de TODO el clúster: su ClusterRole incluye `secrets` (los usa para certificados TLS del Ingress) y está atado con un ClusterRoleBinding | Es el rol que pide el proveedor de Ingress de Traefik; lo dejé funcionando primero | Role + RoleBinding en `mercadoandino` para lo que tiene namespace, y quitar `secrets` mientras no haya TLS |
| Sin límite de tasa en el perímetro: un cliente con token puede saturar | Es la decisión de A09 (balanceador) y su política aún no llega | Middleware `rateLimit` de Traefik o la política de A09; probarlo con Locust (429) |
| Imágenes sin firma y manifiestos por etiqueta, no por digest | Cosign y un controlador de admisión son otra plataforma; el contrato de kind fija `1.0.0` | Firmar en la CI con cosign y desplegar por `@sha256:` |
| Secrets solo en base64 dentro de etcd | kind no cifra en reposo y el clúster es local | Cifrado en reposo y un gestor externo (Vault o el de la nube) |
| Tráfico interno sin TLS | Sin service mesh (fuera de alcance del curso) | mTLS con un mesh, o TLS por servicio |
| Las acciones de GitHub van por etiqueta de versión y no por SHA | Más legible para el curso; Dependabot no está configurado | Fijarlas por SHA y actualizar con Dependabot |
