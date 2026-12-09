# Revisión cruzada · Parcial 2 (C6)

**Regla:** si la documentación muestra algo que el código no hace, es un defecto del documento. Cuando objetivo e implementación divergen, manda la implementación; si lo que falla es el código, se abre un Pull Request que lo corrija.

**Fecha de la revisión:** 28 de noviembre de 2026; actualizada el 29 de noviembre con los PR #7 (A06) y #8 (A10).
**Qué se revisó:**

| Fuente | Estado al revisar |
|---|---|
| `main` de `cleangel196809/aplicaciones_nube_noche` | Sin cambios desde el 10 de noviembre: código del Parcial 1 de ms-catalogo (A01) y ms-confiabilidad (A06), pruebas y CI (A10) y compose (A12). Ninguna acción del Parcial 2 integrada todavía |
| Rama `feat/p2-A03-ms-pagos` (A03, propia) | ms-pagos completo: SQL, JWT, resiliencia, observabilidad; 78 pruebas; `verificar_parcial2.sh` todo `[OK]` |
| Fichas `paquetes-p2/` y `CONVENCIONES-P2.md` | Contratos congelados el 27 de noviembre a las 18:00 |
| PR #7 (A06) · `docs/DISPONIBILIDAD.md` v2 | Propone los SLO por servicio (sección 7) y declara que `docs/SLO.md` manda |
| PR #8 (A10) · `tests/contrato/contratos.yaml` v2 y pruebas | Rutas del Parcial 2 de ms-pagos y ámbitos; pruebas con `helpers_jwt.py` |

## 1. Divergencias encontradas

| Id | Divergencia | Dónde | Cómo se cierra | Estado |
|---|---|---|---|---|
| R1 | Los diagramas de despliegue y contenedores muestran Traefik, Keycloak, PostgreSQL y la pila de observabilidad; el `docker-compose.yml` de `main` solo levanta Consul y ms-catalogo | A12 · `docker-compose.yml` | Los diagramas se marcaron como **objetivo** del Parcial 2 con una nota explícita (`uml/UML-despliegue.md`). El compose lo completa A12 | 🟡 Documentado; pendiente de A12 |
| R2 | `docs/DISPONIBILIDAD.md` asigna a ms-pagos 0,998 «porque depende de una pasarela externa», pero ms-pagos **no llama a ninguna pasarela**: autoriza con la regla `PAGOS_MONTO_MAXIMO` (C4-1 la dibuja punteada desde el Parcial 1) | A06 · `docs/DISPONIBILIDAD.md` | Propuesta a A06: justificar el valor por sus **dos dependencias en serie** (catálogo e inventario). El PR #7 mantiene la frase y agrega «p95 < 800 ms por la pasarela externa». `docs/SLO.md` adopta 99,8 % con la justificación correcta y deja la latencia en 300 ms (medido 20–40 ms) | 🟡 Sigue abierta en el PR #7 |
| R3 | `tests/contrato/contratos.yaml` describe ms-pagos del Parcial 1: le faltan `GET /api/v1/autorizaciones`, `GET …/{id}/eventos`, `DELETE …/{id}` (405), `/health/live`, `/health/ready` y `/metrics` | A10 · `tests/contrato/` | El PR #8 agrega `rutas_p2` (`/health/live`, `/health/ready`, `GET` del listado, `/eventos`) y los ámbitos. **Faltan** `DELETE …/{id}` → 405 y `/metrics` (sección 3) | 🟡 Casi cerrada por el PR #8 |
| R4 | Las pruebas de aceptación `tests/aceptacion/test_s3_pagos.py` llaman a ms-pagos **sin token**. Con la seguridad del Parcial 2 activa, contra el servicio real responderían 401 | A10 · `tests/aceptacion/` | El PR #8 firma los tokens con `tests/helpers_jwt.py` | ✅ Cerrada por el PR #8 |
| R5 | `SEGURIDAD.md` identifica API1 (BOLA) como el riesgo más probable, pero la verificación de dueño en ms-pedidos es una **extensión opcional** de A04 | A04 · ms-pedidos | El modelo de amenazas lo marca **parcial** (no se presenta como resuelto). ms-pagos sí audita quién autorizó y quién anuló | ✅ Documentado con honestidad |
| R6 | (Parcial 1, D3) ms-pagos no se registraba en Consul, y los diagramas v1 lo decían | A03 · ms-pagos | **Corregido en código:** `app/registro_consul.py` registra el servicio con la comprobación `/health/ready` (`tests/test_consul.py`). Los diagramas v2 ya lo muestran | ✅ Cerrado · PR `feat/p2-A03-ms-pagos` |
| R7 | (Parcial 1, observación del docente) El puerto de ms-pagos estaba fijo en el `Dockerfile` | A03 · ms-pagos | **Corregido en código:** el puerto sale de `PUERTO_SERVICIO` (`tests/test_salud.py`); el commit viaja en la rama del Parcial 2 | ✅ Cerrado · PR `feat/p2-A03-ms-pagos` |
| R8 | (Parcial 1, D2) El E2E iba a pedir 9999 unidades esperando 409, pero el límite es 1000 (422) | A10 · A12 | Las pruebas de aceptación del grupo ya piden **101** unidades (`test_s3_pagos.py::test_unidades_superiores_al_disponible_409`) | ✅ Cerrado por A10 |
| R9 | `servicios/ms-pagos/LEEME-PENDIENTE.md` y `docs/arquitectura/LEEME-PENDIENTE.md` siguen en `main` (el PR #2 del Parcial 1 nunca se integró) | A03 · A11 | Se eliminan en los PR del Parcial 2 de A03 y A11 | ✅ Cerrado en los PR del Parcial 2 |
| R10 | Los diagramas v1 (`C4-*.md` y `UML-*.md` en la raíz de `docs/arquitectura/`) describen el Parcial 1: sin seguridad, con estado en memoria y con ms-pagos sin Consul | A11 | Se conservan como **historia** y el README los marca como v1; la versión vigente está en `c4/` y `uml/` | ✅ Cerrado en este PR |
| R11 | `servicios/ms-catalogo` en `main` no tiene `uv.lock` (`verificar_estructura.sh` lo marca como `[ERROR]`) | A01 | Ejecutar `uv lock` y versionarlo | 🟡 Pendiente de A01 |
| R12 | `scripts/verificar_parcial2.sh` revisa también `.venv/`: en una copia local de ms-pagos marca un falso `[ERROR]` en `jwt/jwks_client.py` (código de PyJWT, no del servicio) | Kit del docente | Documentado en el README de ms-pagos; en una copia limpia (`.venv` no se versiona) la regla da `[OK]` | ✅ Documentado |
| R13 | `docs/SLO.md` (A11) daba 99,5 % a pagos, pedidos y BFF; `DISPONIBILIDAD.md` v2 (A06) propone 99,9 / 99,9 / 99,95 / 99,9 / 99,8 / 99,5 %. Dos fuentes con números distintos | A06 · A11 | `docs/SLO.md` adopta los valores del PR #7 y recalcula la cadena: 0,994511 → 237,1 min/mes (151,2 con 2 réplicas de pagos). README de ms-pagos actualizado a 99,8 % / 86,4 min | ✅ Cerrada en este PR |
| R14 | Las pruebas de observabilidad del PR #8 (`tests/observabilidad/test_registros.py`) cargan el `app/observabilidad.py` real de cada servicio, pero el entorno de `tests/` no instala sus dependencias: contra ms-pagos fallan 2 casos con `ModuleNotFoundError: opentelemetry.exporter` (falta `opentelemetry-exporter-prometheus`) | A10 · `tests/pyproject.toml` | Propuesta a A10: agregar `opentelemetry-exporter-prometheus` (y el exportador OTLP) a las dependencias de `tests/`, o saltar la prueba con `pytest.importorskip`. El módulo funciona: `servicios/ms-pagos/tests/test_observabilidad_p2.py` pasa en el entorno del servicio | 🟡 Propuesta enviada |

## 2. Lo que se verificó y **sí** coincide

| Afirmación de la documentación | Verificación |
|---|---|
| Ámbitos de ms-pagos `pagos:autorizar`, `pagos:leer`, `pagos:anular` | `app/dependencias.py` + `tests/test_seguridad_p2.py` |
| Nombres exactos de métricas de ms-pagos | `curl /metrics` (README de ms-pagos) + `tests/test_observabilidad_p2.py` |
| Circuito abierto: 503 en < 1 s con `Retry-After`, sin tocar la red | Medido 0,004 s; `tests/test_resiliencia_p2.py` |
| `DELETE` de un pago → 405 con `Allow: GET` | `tests/test_crud_p2.py::test_delete_responde_405_con_allow` |
| La idempotencia sobrevive al reinicio | `tests/test_persistencia_sql.py::test_idempotencia_sobrevive_al_reinicio` y evidencia con el servidor real |
| SLO de ms-pagos 99,8 % / 86,4 min | Igual en `servicios/ms-pagos/README.md`, `docs/SLO.md` y `docs/DISPONIBILIDAD.md` v2 (PR #7) |
| Puertos 8001–8005, 8080, 8090, 8500, 3000 | Coinciden con `CONVENCIONES.md` y `CONVENCIONES-P2.md` |

## 3. Propuestas enviadas a otras acciones

- **A06 (R2):** en `docs/DISPONIBILIDAD.md` reemplazar «Depende de una pasarela externa que no controlamos» por «Depende en serie de ms-catalogo y ms-inventario». Los números no cambian.
- **A06 (R2, PR #7):** reemplazar «Depende de una pasarela externa que no controlamos» por «Depende en serie de ms-catalogo y ms-inventario», y la latencia de pagos de 800 ms a 300 ms. La disponibilidad (99,8 %) no cambia.
- **A10 (R3, PR #8):** completar `rutas_p2` de ms-pagos con lo que falta:
  ```yaml
  /api/v1/autorizaciones/{autorizacion_id}: {get: 200, delete: 405}
  /metrics: {get: 200}
  ```
- **A10 (R14, PR #8):** en `tests/pyproject.toml` agregar `opentelemetry-exporter-prometheus`, o usar `pytest.importorskip("opentelemetry.exporter.prometheus")` en `test_registros.py`.
- **A12 (R1):** agregar al compose ms-pagos con `PUERTO_SERVICIO=8004`, `HOST_ANUNCIADO=ms-pagos`, `CONSUL_URL`, `PAGOS_URL_BD=sqlite:////datos/ms-pagos.db` y un volumen `pagos-data:/datos`.
- **A01 (R11):** `cd servicios/ms-catalogo && uv lock` y versionar el archivo.
