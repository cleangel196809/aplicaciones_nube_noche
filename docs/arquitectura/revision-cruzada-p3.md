# Revisión de coherencia · Proyecto final (F4)

**Regla:** si un diagrama o una ADR afirma algo que el código no hace, es un defecto del documento (o un PR al código).

**Fecha:** 6 de diciembre de 2026. **Qué se revisó:** `main` (sin integraciones desde el 10 de noviembre), las ramas `feat/p3-A03-ms-pagos` y `feat/p3-A11-arquitectura`, y la ficha del Proyecto final (contrato de despliegue §7).

## 1. Afirmaciones verificadas contra el código

| Afirmación | Documento | Dónde se comprueba | Resultado |
|---|---|---|---|
| 3 réplicas, `maxUnavailable: 0`, `maxSurge: 1` | C4-4, ADR-012 | `servicios/ms-pagos/k8s/deployment.yaml` | ✅ coincide |
| Liveness en `/health/live`, readiness en `/health/ready`, startup en `/health/live` | C4-4, ADR-011 | `k8s/deployment.yaml`; `app/rutas/salud.py` (readiness hace `SELECT 1`) | ✅ |
| `terminationGracePeriodSeconds` 30 = preStop 5 + uvicorn 20 + 5 | C4-4, ADR-P3-02 | `k8s/deployment.yaml`, `k8s/configmap.yaml` (`PAGOS_APAGADO_SEGUNDOS`), `app/__main__.py` | ✅ |
| UID 10001, no root, sin capacidades | ADR-010, SEGURIDAD §5 K1 | `Dockerfile` (`USER 10001`), `securityContext` | ✅ |
| Secret no versionado | SEGURIDAD §5 K2 | Solo `k8s/plantillas/secret.ejemplo.yaml`; `make secretos` | ✅ |
| Idempotencia reservada en la base | ADR-014, UML-casos-criticos-v3 | `app/repositorios/sql.py::reservar`; `tests/test_p3_idempotencia_replicas.py` | ✅ |
| Requests 100m/128Mi, limits 500m/256Mi | C4-4 | `k8s/deployment.yaml` | ✅ (valores de partida del contrato §7) |
| Imagen `mercadoandino/ms-pagos:1.0.0`, Service `ms-pagos:80 → 8004` | C4-4 | `k8s/service.yaml`, `Makefile` | ✅ contrato §7 |
| SLO de ms-pagos 99,8 % / 86,4 min, p95 < 300 ms | SLO.md | `servicios/ms-pagos/README.md` (SLI y SLO) | ✅ |

## 2. Divergencias encontradas y cómo se cerraron

| Id | Divergencia | Cómo se cierra | Estado |
|---|---|---|---|
| P1 | ADR-004 afirmaba «una base por servicio», pero ms-pagos usaba SQLite **por proceso**: con 3 réplicas habría 3 bases y la idempotencia no se compartiría | ms-pagos pasa a PostgreSQL propio (`k8s/base-datos.yaml`); SQLite queda solo para local y pruebas | ✅ cerrada en `feat/p3-A03-ms-pagos` |
| P2 | El candado de idempotencia era por proceso: en Kubernetes dos pods podían cobrar dos veces (riesgo no documentado en el Parcial 2) | ADR-014 y reserva atómica en la base | ✅ cerrada |
| P3 | El OpenAPI de ms-pagos no declaraba el máximo de `limite` ni el 400 por cuerpo malformado; un SKU con caracteres de control producía 500 (hallado por Schemathesis) | Contrato y validación corregidos (`app/esquemas.py`, `app/rutas/autorizaciones.py`) | ✅ cerrada |
| P4 | El kit del docente usa `aquasecurity/trivy-action@0.33.1` (sin la `v`); esa etiqueta no existe en el repositorio de la acción | El flujo de ms-pagos usa `@v0.36.0` | ✅ cerrada (avisar a A10) |
| P5 | C4-4 dibuja Traefik, Keycloak y la pila de observabilidad, que aún no están en `main` | Marcados como 🟡 objetivo en C4-4; la prueba aislada de ms-pagos usa dobles con los mismos nombres de Service | 🟡 pendiente de A08, A09, A12 |
| P6 | Ninguna acción del Parcial 2 (PR #9 a #14) se ha integrado en `main`; el Proyecto final se construyó sobre las ramas del Parcial 2 | Las ramas `feat/p3-*` salen de las del Parcial 2; si el docente integra primero esos PR, no hay conflictos (solo agregan archivos o cambian los mismos que ya traen) | 🟡 depende del docente |
