# Registro de decisiones de arquitectura (ADR) · MercadoAndino v3

Una ADR por decisión mayor, con contexto, decisión, consecuencias (costo, mitigación y evidencia
medida) y alternativas descartadas. Cómo se escriben y cuándo se reemplazan: [ADR-0001](0001-registrar-decisiones-con-adr.md).
La etapa «reglas» de la tubería falla si una ADR de esta carpeta no aparece en esta tabla.

| ADR | Decisión | Estado | Dueño |
|---|---|---|---|
| [0001](0001-registrar-decisiones-con-adr.md) | Registrar las decisiones como ADR numeradas en `docs/adr/` | aceptada | A10 |
| [0002](0002-kind-un-nodo.md) | kind con un solo nodo y el perímetro solo en 127.0.0.1:8080 | aceptada | A10 |
| [0003](0003-imagen-alpine-multietapa.md) | Imagen multietapa en Alpine con uv, uid 10001 | aceptada | A06 |
| [0004](0004-simuladores-para-lo-que-falta.md) | Simuladores que cumplen el contrato para los servicios que aún no llegan | aceptada | A10 |
| [0005](0005-traefik-con-ingress-como-perimetro.md) | Traefik con objetos Ingress estándar como perímetro | aceptada (A09 puede reemplazarla) | A10 |
| [0006](0006-keycloak-simulado.md) | Emisor de tokens simulado en lugar de Keycloak real en kind | aceptada | A10 |
| [0007](0007-tokens-de-servicio-con-client-credentials.md) | Cada servicio pide su token con client_credentials y lo mínimo | aceptada | A10 |
| [0008](0008-sondas-sin-dependencias-ajenas.md) | Vida solo mira el proceso; «listo» solo mira lo propio | aceptada | A10 |
| [0009](0009-secretos-generados-al-desplegar.md) | Secretos generados al desplegar, nunca en Git ni en la imagen | aceptada | A10 |
| [0010](0010-etiquetas-por-sha-nunca-latest.md) | Imágenes por SHA del commit, nunca latest | aceptada | A10 |
| [0011](0011-contrato-frente-a-extremo-a-extremo.md) | **Contrato frente a extremo a extremo**: contrato en cada push, E2E solo 3 o 4 recorridos | aceptada | A10 |
| [0012](0012-tuberia-con-puertas-y-pruebas-intermitentes.md) | Tubería con puertas; ninguna prueba intermitente en verde | aceptada | A10 |
| [0013](0013-base-de-datos-por-servicio.md) | Base PostgreSQL propia para ms-confiabilidad | aceptada | A06 |
| [0014](0014-hpa-confiabilidad.md) | HPA de ms-confiabilidad: 3 a 6 réplicas al 70 % de CPU | aceptada | A06 |
| [0015](0015-muestreo-de-trazas-por-segundo.md) | Muestreo de trazas con tope por segundo | aceptada | A10 |
| [0016](0016-circuito-propio-asincrono.md) | Circuito propio hacia la base en vez de pybreaker | aceptada | A06 |
| [0017](0017-keep-alive-servidor-mayor-que-cliente.md) | Keep-alive del servidor (65 s) mayor que el del cliente | aceptada | A06 |
| [0018](0018-carga-dentro-de-la-red-de-kind.md) | Locust en un contenedor dentro de la red de kind | aceptada | A10 |
| [0019](0019-circuito-del-bff-hacia-inventario.md) | Circuito del BFF hacia inventario (lo pidió el caos E2) | aceptada | A10 |

Las de despliegue son 0002, 0003, 0005, 0008, 0009, 0010, 0014 y 0018; las de pruebas, 0004, 0011,
0012 y 0018. Los compañeros que integren su servicio agregan las suyas desde la 0020 (por ejemplo,
A07 «overlays frente a Helm», A08 «Service/DNS frente a Consul» y «caché del JWKS», A09 «Ingress
frente a Gateway API»).
