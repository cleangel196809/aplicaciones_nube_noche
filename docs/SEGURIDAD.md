# Seguridad de la plataforma MercadoAndino v2

Autor: Andrés Camilo Cortés Vela (A11) · Revisado contra el código el 28 de noviembre de 2026; §5 (contenedor y Kubernetes) agregada el 6 de diciembre para el Proyecto final.

Tokens: JWT **RS256** emitidos por Keycloak (`http://localhost:8090/realms/mercadoandino`), audiencia `mercadoandino-api`, permisos en la reclamación `scope`. Cada servicio valida el token por sí mismo (confianza cero, [ADR-005](arquitectura/adr/ADR-005-jwt-rs256-jwks.md)).

## 1. Matriz ámbito × operación

Regla común: **sin token o token inválido → 401** con `WWW-Authenticate: Bearer`; **token válido sin el ámbito → 403** `{"detail":"Se requiere el ambito X"}`. Nunca 500.

| Servicio | Operación | Ámbito | Sin token | Ámbito insuficiente |
|---|---|---|---|---|
| ms-catalogo | `GET /api/v1/productos`, `GET /api/v1/productos/{sku}` | público | 200 | 200 |
| ms-catalogo | `POST`, `PUT`, `PATCH /api/v1/productos…` | `catalogo:escribir` | 401 | 403 |
| ms-catalogo | `DELETE /api/v1/productos/{sku}` (lógico), `POST …/restauracion` | `catalogo:eliminar` | 401 | 403 |
| ms-inventario | `GET /api/v1/existencias…`, `GET …/reservas`, `GET …/ajustes` | `inventario:leer` | 401 | 403 |
| ms-inventario | `POST /api/v1/existencias/{sku}/reservas`, `DELETE …/reservas/{id}` | `inventario:reservar` | 401 | 403 |
| ms-inventario | `POST`, `PUT`, `DELETE /api/v1/existencias…`, `POST …/ajustes` | `inventario:ajustar` | 401 | 403 |
| ms-pagos | `POST /api/v1/autorizaciones` | `pagos:autorizar` | 401 | 403 |
| ms-pagos | `GET /api/v1/autorizaciones`, `GET /{id}`, `GET /{id}/eventos` | `pagos:leer` | 401 | 403 |
| ms-pagos | `PUT /api/v1/autorizaciones/{id}/anulacion` | `pagos:anular` | 401 | 403 |
| ms-pagos | `DELETE /api/v1/autorizaciones/{id}` | — (siempre **405**, `Allow: GET`) | 405 | 405 |
| ms-pedidos · bff-web | `POST`, `PATCH` de pedidos / compras | `pedidos:crear` | 401 | 403 |
| ms-pedidos · bff-web | `GET` de pedidos / compras | `pedidos:leer` | 401 | 403 |
| ms-pedidos · bff-web | `PUT …/cancelacion`, `DELETE` | `pedidos:cancelar` | 401 | 403 |
| bff-web | `GET /bff/v1/catalogo`, `GET /bff/v1/fichas/{sku}` | público | 200 | 200 |
| ms-confiabilidad | `GET` de escenarios, `POST` de cálculos | `confiabilidad:leer` | 401 | 403 |
| ms-confiabilidad | `POST`, `PUT`, `PATCH`, `DELETE` de escenarios | `confiabilidad:escribir` | 401 | 403 |
| todos | `/health`, `/health/live`, `/health/ready`, `/metrics` | público (sin datos de negocio) | 200 | 200 |

### Perfiles del realm y lo que pueden hacer

| Perfil | Puede | No puede (403) |
|---|---|---|
| `ana.cliente` | Comprar, consultar y cancelar sus compras; su token se propaga a inventario (`reservar`) y pagos (`autorizar`, `anular`) | Ajustar inventario, editar el catálogo |
| `omar.operador` | Editar catálogo, ajustar inventario, consultar pagos, escenarios de confiabilidad | Eliminar productos (`catalogo:eliminar`), cancelar pedidos, anular pagos |
| `admin.mercado` | Todo | — |

## 2. Modelo de amenazas (OWASP API Security Top 10, edición 2023)

Ocho riesgos aplicados a MercadoAndino. Cada mitigación cita **dónde verificarla** en el repositorio. La columna «Estado» distingue lo ya comprobado con código de lo que depende de otra acción.

| Riesgo OWASP | Cómo aplica a MercadoAndino | Mitigación | Evidencia en el repositorio | Estado |
|---|---|---|---|---|
| **API1 · Autorización a nivel de objeto (BOLA)** | `ana.cliente` cambia el id en `PUT /bff/v1/compras/{id}/cancelacion` y cancela el pedido de otra persona | `creado_por` = `sub` del token; solo el dueño (o `admin`) cancela. En pagos, la auditoría registra **quién** anuló cada pago | `servicios/ms-pagos/tests/test_seguridad_p2.py::test_eventos_guardan_quien_autorizo_y_quien_anulo`; verificación de dueño en ms-pedidos = extensión de A04 | ⚠️ Parcial: auditoría lista; la verificación del dueño depende de A04 |
| **API2 · Autenticación rota** | Un atacante envía un token con `alg=none`, firmado con HS256 usando la clave pública, expirado, de otra audiencia o de otro emisor | `algorithms=["RS256"]` fijo; `require` de `exp`, `iat`, `iss`, `aud`, `sub`; emisor y audiencia desde la configuración; `seguridad_activa=false` imposible en dev/prod | `servicios/ms-pagos/app/seguridad.py`; `tests/test_seguridad_p2.py::test_tokens_invalidos_401` (6 casos) y `test_seguridad_no_se_puede_apagar_fuera_de_local` | ✅ |
| **API3 · Autorización a nivel de propiedad** | El cliente envía `autorizada_por` o `ajustado_por` en el cuerpo para culpar a otro, o el BFF expone `reserva_id` y `autorizacion_id` | Los campos de autoría salen **solo** del `sub`; esquemas de entrada distintos de los de salida (el cuerpo no acepta autoría); el BFF oculta campos internos | `servicios/ms-pagos/app/esquemas.py` (`AutorizacionCrear` no tiene campos de autoría); A02 regla 2; A05 regla 1 | ✅ en ms-pagos |
| **API4 · Consumo ilimitado de recursos** | Ráfagas contra el catálogo público o contra `POST /autorizaciones` agotan conexiones y CPU | Límite de tasa en Traefik (429 sin llegar al servicio) y tamaño máximo de cuerpo; mamparo de 20 autorizaciones simultáneas (503 + `Retry-After`); paginación con `limite` máximo (422) | `servicios/ms-pagos/tests/test_resiliencia_p2.py::test_mamparo_lleno_responde_503_con_retry_after`; `tests/test_crud_p2.py::test_listado_parametros_invalidos_422`; Traefik = A09 | ⚠️ ms-pagos ✅; perímetro pendiente de A09 |
| **API5 · Autorización a nivel de función** | `omar.operador` llama directamente a `PUT /api/v1/autorizaciones/{id}/anulacion` saltándose el BFF | Cada **operación** declara su ámbito con `requiere_ambito(...)`; el servicio no confía en que el BFF haya filtrado | `servicios/ms-pagos/app/dependencias.py`; `tests/test_seguridad_p2.py::test_sin_ambito_403_con_mensaje` y el caso «ana no puede anular» | ✅ |
| **API6 · Acceso sin restricción a flujos de negocio sensibles** | Un *bot* repite compras para acaparar el stock de una promoción, o reintenta un pago hasta cobrar varias veces | `Idempotency-Key` persistente (un reintento devuelve el mismo pago, incluso tras reiniciar); límite de tasa por cliente en el perímetro | `servicios/ms-pagos/tests/test_persistencia_sql.py::test_idempotencia_sobrevive_al_reinicio` | ✅ idempotencia · ⚠️ tasa por cliente (A09) |
| **API8 · Configuración de seguridad incorrecta** | `/docs` abierto en producción, puertos internos publicados, secretos en Git, registros con tokens | `/docs` se apaga con `entorno=prod`; solo Traefik y consolas publicadas; `.env` fuera de Git; filtro que censura tokens y tarjetas en los registros | `servicios/ms-pagos/tests/test_salud.py::test_prod_apaga_docs`; `tests/test_observabilidad_p2.py::test_el_token_del_usuario_nunca_sale_en_los_registros`; `scripts/verificar_parcial2.sh` (sin tokens ni `client_secret` versionados) | ✅ |
| **API10 · Consumo inseguro de APIs** | ms-pagos confía ciegamente en lo que responde inventario (cuerpo malformado, 5xx, lentitud) | Respuestas validadas (`precio` a `Decimal`, `disponible` a `int`; si no, 502); timeouts en los cuatro relojes; cortocircuito; un 401/403 de inventario se traduce a 403 y no se oculta | `servicios/ms-pagos/app/clientes/base.py`, `catalogo.py`, `inventario.py`; `tests/test_seguridad_p2.py::test_inventario_rechaza_el_token_403` | ✅ |

**Riesgo más probable en MercadoAndino: API1 (BOLA).** Todos los recursos se identifican por un id en la URL y el cliente puede cambiarlo. La autenticación (API2) y los ámbitos (API5) **no** lo evitan: `ana.cliente` tiene `pedidos:cancelar` legítimamente. Solo lo frena comparar el `sub` del token con el `creado_por` del recurso. Hoy la mitigación es parcial: ms-pagos ya guarda quién autorizó y quién anuló, así que cualquier abuso queda **auditado**, pero la verificación del dueño en ms-pedidos es la extensión opcional de A04. Ver la divergencia R5 en [`arquitectura/revision-cruzada-p2.md`](arquitectura/revision-cruzada-p2.md).

## 3. Política de secretos y rotación

| Secreto | Dónde vive | Rotación |
|---|---|---|
| Clave privada de firma del realm | Solo dentro de Keycloak | Keycloak publica la nueva clave en el JWKS con otro `kid`; los servicios la descargan solos (caché 300 s); la vieja se retira cuando expiran sus tokens |
| Secretos de cliente (`svc-pedidos`, `svc-pagos`, `svc-bff`) | `.env` (no versionado) o `/run/secrets` | Regenerar en Keycloak y reiniciar solo el servicio afectado |
| Contraseña de PostgreSQL | `.env` / `/run/secrets` | Cambiar en la base y en la variable; reiniciar inventario |
| Tokens de usuario | Solo en memoria del cliente y en la cabecera de cada petición | Vida corta (5 a 15 min); nunca se guardan ni se registran |

Si un secreto llega a Git, **borrar el archivo no basta**: queda en el historial. Se rota de inmediato y se reescribe el historial si el repositorio es público.

## 4. Qué se registra y qué jamás se registra

| Se registra | Jamás se registra |
|---|---|
| `servicio`, `request_id`, `trace_id`, `span_id`, `ruta`, `metodo`, `estado`, `duracion_ms` | Tokens y la cabecera `Authorization` |
| `sub` del usuario en los **eventos de auditoría** (base de datos, no registros) | Contraseñas y secretos de cliente |
| Resultado de negocio (`autorizada`, `rechazada`, `sin_stock`…) | Números de tarjeta, CVV, documentos de identidad |
| Nombre de la excepción en errores técnicos | Correos y teléfonos |

Mecanismo: procesador de structlog que reemplaza por `***` cualquier clave sensible (`servicios/ms-pagos/app/observabilidad.py`, `CLAVES_PROHIBIDAS`). Verificado por `tests/test_observabilidad_p2.py::test_datos_prohibidos_se_censuran`.

## 5. Modelo de amenazas del contenedor y de Kubernetes (Proyecto final)

Con el sistema en un clúster aparecen superficies que no existían en Compose: la imagen, el usuario del contenedor, los Secret, la red entre pods y la API de Kubernetes. Se usa STRIDE por activo; cada mitigación cita dónde verificarla.

| # | Activo | Amenaza (STRIDE) | Escenario en MercadoAndino | Mitigación | Evidencia | Estado |
|---|---|---|---|---|---|---|
| K1 | **Usuario del contenedor** | Elevación de privilegios | Una vulnerabilidad de ejecución remota en una dependencia da shell como root, que puede escribir en el sistema de archivos o abusar de capacidades del kernel | `USER 10001` en la imagen; `runAsNonRoot`, `runAsUser: 10001`, `allowPrivilegeEscalation: false`, `capabilities: drop [ALL]`, `readOnlyRootFilesystem: true` (solo `/tmp` en `emptyDir`), `seccompProfile: RuntimeDefault` | `servicios/ms-pagos/Dockerfile`; `k8s/deployment.yaml`; `docker run --rm --entrypoint id IMG -u` → `10001` (`evidencias/01-imagen.txt`) | ✅ ms-pagos |
| K2 | **Secretos** | Divulgación de información | La contraseña de la base queda en Git, en una capa de la imagen (`ENV`/`COPY .env`) o en el manifiesto | La imagen no lleva secretos (`.dockerignore` excluye `.env*`; `docker history` sin coincidencias); el `Secret` se crea en el clúster con una contraseña aleatoria (`make secretos`) y solo se versiona una plantilla; el CI usa PostgreSQL efímero sin contraseña | `evidencias/01-imagen.txt` (búsqueda en `docker history`); `k8s/plantillas/secret.ejemplo.yaml`; `Makefile` | ✅ |
| K3 | **Secretos en el clúster** | Divulgación | Un `Secret` está en **base64, no cifrado**: quien pueda leer Secret del namespace (o etcd) ve la contraseña | `automountServiceAccountToken: false` (el pod no puede consultar la API); en producción: cifrado de etcd en reposo y un gestor externo (extensión de A07) | `k8s/deployment.yaml` | ⚠️ aceptado en kind; deuda declarada |
| K4 | **Red entre pods** | Manipulación / divulgación | Por omisión cualquier pod habla con cualquier otro: un pod comprometido de confiabilidad podría llamar a `pagos-db:5432` | Una base por servicio con credencial propia (ADR-004); cada servicio valida el JWT (confianza cero, ADR-005), así que el acceso por red no basta para operar | `servicios/ms-pagos/app/seguridad.py` | ⚠️ falta `NetworkPolicy` (solo ms-pagos → pagos-db): deuda declarada |
| K5 | **Imágenes y cadena de suministro** | Manipulación | Se despliega una imagen con CVE críticas, o una etiqueta mutable (`latest`) cambia por debajo | Versión fija (`1.0.0`) y **SHA del commit** desde CI; trivy detiene el flujo con CVE CRITICAL/HIGH con parche; `pip-audit` sobre las dependencias de Python; `uv.lock` con `--frozen` | `.github/workflows/ms-pagos.yml` (trivy, pip-audit) | ✅ ms-pagos |
| K6 | **Disponibilidad del pod** | Denegación de servicio | Un pod sin límites consume la memoria del nodo y tumba a los demás; o una ráfaga agota las conexiones | `requests`/`limits` en todos los contenedores (OOMKilled solo afecta al pod culpable); mamparo de 20 autorizaciones; `PodDisruptionBudget` `minAvailable: 2`; límite de tasa en el perímetro (A09) | `k8s/deployment.yaml`, `k8s/pdb.yaml` | ✅ ms-pagos · ⚠️ perímetro (A09) |
| K7 | **Sondas** | Denegación de servicio (autoinfligida) | Una liveness que consulta la base reinicia las 3 réplicas cuando la base tarda | Liveness solo del proceso; la base en readiness (ADR-011) | `evidencias/08-readiness.txt`: base caída → `NotReady`, `REINICIOS` sin cambio | ✅ |
| K8 | **API de Kubernetes / RBAC** | Elevación | Un desarrollador con `cluster-admin` en el clúster compartido borra el namespace o lee todos los Secret | Fuera del alcance de kind (un solo usuario); en producción, RBAC por namespace y solo el CI despliega | — | ⚠️ deuda declarada |

**Amenaza abierta más importante:** K4 (sin `NetworkPolicy`). Hoy la mitiga la confianza cero (cada servicio valida el token) y una credencial de base por servicio, pero cualquier pod del namespace puede abrir una conexión TCP a `pagos-db`. Se deja abierta a propósito y declarada: una política sin una prueba que demuestre que el CNI del clúster la aplica sería seguridad solo en papel. El paso siguiente es agregar la política «solo `app: ms-pagos` entra a `pagos-db:5432`» y una verificación en `e2e-k8s.sh` que intente conectarse desde otro pod y espere el rechazo.
