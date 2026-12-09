# Arquitectura de MercadoAndino (A11)

Arquitectura **objetivo** (C4 y UML), decisiones (ADR), seguridad y objetivos de servicio de la plataforma, contrastados con la arquitectura **de implementación** (el código en `servicios/` y `plataforma/`). Cuando las dos divergen manda el código: las divergencias y cómo se cerraron están en [`revision-cruzada-p2.md`](revision-cruzada-p2.md).

Todos los diagramas están en **Mermaid** y GitHub los dibuja al abrir cada archivo.

## Versión vigente: Proyecto final (v3)

La v3 no cambia la arquitectura del Parcial 2: cambia **dónde y cómo corre** (imágenes, Kubernetes en kind, tres réplicas, pruebas de contrato y CI). Los documentos de la v2 siguen vigentes y se completan con estos:

| Archivo | Contenido | Criterio |
|---|---|---|
| [`c4/C4-4-despliegue-kubernetes.md`](c4/C4-4-despliegue-kubernetes.md) | Clúster, namespace, Deployments ×3, Services, StatefulSets, perímetro, Keycloak y observabilidad; diferencias con lo implementado | F1 · F2 |
| [`uml/UML-casos-criticos-v3.md`](uml/UML-casos-criticos-v3.md) | Los dos casos de uso críticos (comprar y cancelar) y la secuencia «reintento de pago durante un rollout» | F1 |
| [`../SEGURIDAD.md`](../SEGURIDAD.md) §5 | Modelo de amenazas del contenedor y de Kubernetes (usuario, secretos, red, imágenes, RBAC) | F2 |
| [`trazabilidad-v3.md`](trazabilidad-v3.md) | Requisito del cliente → servicio → prueba; requisito más débil; doce factores en Kubernetes | F3 |
| [`adr/`](adr/) ADR-009 a ADR-014 | Kubernetes con manifiestos, imagen multietapa no root, sondas, RollingUpdate, panal de pruebas, idempotencia entre réplicas (**14 ADR** en total) | F4 |
| [`revision-cruzada-p3.md`](revision-cruzada-p3.md) | Coherencia de los diagramas y las ADR con el código | F4 |
| [`../SLO.md`](../SLO.md) §6 | SLO por servicio verificados con la medición real de Locust y de `/metrics` | F5 |
| [`../LISTA-PRODUCCION.md`](../LISTA-PRODUCCION.md) | Lista de verificación de producción con evidencia por casilla y deuda técnica | F6 |

### Índice de las 14 ADR

| ADR | Decisión | Proyecto |
|---|---|---|
| [001](adr/ADR-001-monorepo.md) | Monorepo | Parcial 1 |
| [002](adr/ADR-002-descubrimiento.md) | Descubrimiento con Consul | Parcial 1 |
| [003](adr/ADR-003-comunicacion.md) | REST síncrono y saga orquestada | Parcial 1 |
| [004](adr/ADR-004-base-por-servicio.md) | Una base por servicio | Parcial 2 |
| [005](adr/ADR-005-jwt-rs256-jwks.md) | JWT RS256 con JWKS en cada servicio | Parcial 2 |
| [006](adr/ADR-006-resiliencia.md) | Reintento con jitter, cortocircuito y mamparo | Parcial 2 |
| [007](adr/ADR-007-opentelemetry.md) | OpenTelemetry | Parcial 2 |
| [008](adr/ADR-008-borrado-logico.md) | Borrado lógico o físico según el recurso | Parcial 2 |
| [009](adr/ADR-009-kubernetes-kind-manifiestos.md) | Kubernetes en kind con manifiestos planos | Proyecto final |
| [010](adr/ADR-010-imagen-multietapa-no-root.md) | Imagen multietapa, slim, UID 10001 | Proyecto final |
| [011](adr/ADR-011-sondas-liveness-readiness.md) | Liveness solo del proceso, readiness con la base | Proyecto final |
| [012](adr/ADR-012-rollingupdate.md) | RollingUpdate `maxUnavailable: 0` | Proyecto final |
| [013](adr/ADR-013-panal-de-pruebas.md) | Panal de pruebas: contrato antes que E2E | Proyecto final |
| [014](adr/ADR-014-idempotencia-entre-replicas.md) | Idempotencia decidida en la base, no en el proceso | Proyecto final |

## Parcial 2 (v2, vigente)

La v2 suma Keycloak, Traefik, una base por servicio, resiliencia y observabilidad.

| Archivo | Contenido | Criterio |
|---|---|---|
| [`c4/C4-1-contexto.md`](c4/C4-1-contexto.md) | Sistema, perfiles del realm, Keycloak como identidad | C1 |
| [`c4/C4-2-contenedores.md`](c4/C4-2-contenedores.md) | Traefik :8000, seis servicios con tipo y puerto, una base por servicio, Keycloak, Consul, Collector/Tempo/Loki/Prometheus/Grafana | C1 |
| [`c4/C4-3-componentes-ms-pagos.md`](c4/C4-3-componentes-ms-pagos.md) | Componentes reales de ms-pagos: seguridad, resiliencia, repositorio SQL, observabilidad | C1 |
| [`uml/UML-secuencia-compra-token.md`](uml/UML-secuencia-compra-token.md) | Compra con el token propagado de servicio en servicio | C2 |
| [`uml/UML-secuencia-cancelacion.md`](uml/UML-secuencia-cancelacion.md) | Cancelación (saga inversa) con falla a la mitad en cada paso | C2 |
| [`uml/UML-secuencia-circuito.md`](uml/UML-secuencia-circuito.md) | Apertura, semiapertura y cierre del circuito de inventario, con tiempos medidos | C2 |
| [`uml/UML-despliegue.md`](uml/UML-despliegue.md) | Despliegue del compose con perímetro, identidad, bases y observabilidad | C2 |
| [`adr/ADR-004-base-por-servicio.md`](adr/ADR-004-base-por-servicio.md) | Una base por servicio | C3 |
| [`adr/ADR-005-jwt-rs256-jwks.md`](adr/ADR-005-jwt-rs256-jwks.md) | JWT RS256 validado en cada servicio con el JWKS | C3 |
| [`adr/ADR-006-resiliencia.md`](adr/ADR-006-resiliencia.md) | Reintento con jitter, cortocircuito por dependencia y mamparo | C3 |
| [`adr/ADR-007-opentelemetry.md`](adr/ADR-007-opentelemetry.md) | OpenTelemetry para trazas, registros y métricas | C3 |
| [`adr/ADR-008-borrado-logico.md`](adr/ADR-008-borrado-logico.md) | Borrado lógico o físico según el recurso | C3 |
| [`../SEGURIDAD.md`](../SEGURIDAD.md) | Matriz ámbito × operación y modelo de amenazas OWASP API Top 10 | C4 |
| [`../SLO.md`](../SLO.md) | SLI y SLO de los seis servicios, presupuesto de error y alertas | C5 |
| [`revision-cruzada-p2.md`](revision-cruzada-p2.md) | Divergencias entre documentación y código, y cómo se cerraron | C6 |

## Cómo leer los diagramas C4

| Nivel | Pregunta que responde | Audiencia |
|---|---|---|
| 1 · Contexto | ¿Qué es el sistema, quién lo usa y con qué sistemas externos habla? | Cliente, gerencia, personas no técnicas |
| 2 · Contenedores | ¿En qué piezas desplegables se divide, con qué tecnología, dónde guarda sus datos y cómo se comunican? | Desarrollo, operaciones, revisión de arquitectura |
| 3 · Componentes | ¿Cómo está organizado por dentro un contenedor y qué hace cada parte? | Quienes programan o revisan ese servicio |

El nivel 4 (código) no se dibuja: es el propio código.

## Versión anterior: Parcial 1 (v1, se conserva como historia)

Estos archivos describen la plataforma del Parcial 1 (sin seguridad, con estado en memoria). **No** describen el estado actual; se conservan para ver cómo evolucionó la arquitectura.

| Archivo | Contenido |
|---|---|
| [`C4-1-contexto.md`](C4-1-contexto.md) · [`C4-2-contenedores.md`](C4-2-contenedores.md) · [`C4-3-componentes-ms-pedidos.md`](C4-3-componentes-ms-pedidos.md) | C4 v1 (el nivel 3 de ms-pedidos sigue siendo una buena referencia de la saga) |
| [`UML-componentes.md`](UML-componentes.md) · [`UML-secuencia-compra.md`](UML-secuencia-compra.md) · [`UML-despliegue.md`](UML-despliegue.md) | UML v1 |
| [`clasificacion-servicios.md`](clasificacion-servicios.md) | Tabla de decisión de la semana 2 (sigue vigente: los tipos no cambiaron) |
| [`trazabilidad.md`](trazabilidad.md) | Requerimiento → API, doce factores y revisión cruzada del Parcial 1 |
| [`glosario.md`](glosario.md) | Lenguaje del dominio (vigente) |
| [`adr/ADR-001`](adr/ADR-001-monorepo.md) · [`002`](adr/ADR-002-descubrimiento.md) · [`003`](adr/ADR-003-comunicacion.md) | Monorepo, descubrimiento con Consul, REST y saga orquestada (vigentes) |

## Leyenda común

| Color | Tipo |
|---|---|
| 🟥 rojo | Perimetral (Traefik) |
| 🟩 verde | API (`bff-web`) |
| 🟧 naranja | Compuesto (`ms-pedidos`) |
| 🟦 azul | Core (`ms-catalogo`, `ms-inventario`, `ms-pagos`, `ms-confiabilidad`) |
| 🟪 morado | Plataforma (Keycloak, Consul) |
| amarillo | Observabilidad |
| celeste | Bases de datos |
| borde punteado | Fuera de alcance (pasarela de pagos) |

## Formato de las ADR

Cada ADR tiene **estado, fecha, contexto, alternativas consideradas, decisión, consecuencias y evidencia en el repositorio**. Una ADR aceptada no se edita para cambiar la decisión: se escribe otra que la reemplaza.
