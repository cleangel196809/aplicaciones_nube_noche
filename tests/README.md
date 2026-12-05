# Pruebas transversales de MercadoAndino (A10)

Autor: Carlos Andrés Wilches Guerra · Acción A10

Estas pruebas **no reemplazan** las pruebas unitarias de cada servicio. Son la red de seguridad del grupo: verifican que los servicios cumplen lo acordado en las fichas.

## Por qué hay simuladores

El día de la entrega varios servicios aún no existían. Por indicación del docente, las pruebas corren contra **simuladores** (`simuladores/`) que implementan el mismo contrato que las fichas:

| Simulador | Simula | Qué tiene |
|---|---|---|
| `simuladores/inventario.py` | `ms-inventario` (A02) | Existencias y reservas en memoria, 404/409/422, configuración `INVENTARIO_` |
| `simuladores/pagos.py` | `ms-pagos` (A03) | Autorizaciones, `Idempotency-Key`, consulta a inventario por HTTP con timeout, 503/504/502 |
| `simuladores/balanceador.py` | registro (A08) y balanceador (A09) | Chequeo `/health` y reparto ponderado por pesos |

Cada prueba usa el **servicio real** si se define su URL, y el simulador si no:

| Variable | Ejemplo |
|---|---|
| `URL_MS_INVENTARIO` | `http://localhost:8002` |
| `URL_MS_PAGOS` | `http://localhost:8004` |
| `URL_MS_CATALOGO`, `URL_MS_PEDIDOS`, `URL_BFF_WEB`, `URL_MS_CONFIABILIDAD` | Solo para las pruebas de contrato (por defecto `http://localhost:<puerto>`) |

La prueba `test_simulador_cumple_contrato` garantiza que los simuladores respetan `contratos.yaml`. Si no lo respetaran, las pruebas de aceptación darían un resultado falso.

## Cómo ejecutar

Desde la carpeta `tests/`:

```bash
uv sync
uv run pytest -v                   # todo (contrato, aceptación con simuladores y resiliencia)
uv run pytest contrato -v          # solo contrato
uv run pytest aceptacion -v        # solo aceptación (semanas 1 a 4)
uv run pytest -m resiliencia -v    # solo resiliencia con contenedores reales
```

Contra la plataforma real levantada con `docker compose up`:

```bash
set URL_MS_INVENTARIO=http://localhost:8002
set URL_MS_PAGOS=http://localhost:8004
uv run pytest -v
```

Las pruebas que dependen de un servicio apagado se **saltan** (`SKIPPED`) con un mensaje que dice qué levantar. Nunca fallan en silencio, y las pruebas del detector y de los simuladores corren siempre, así el CI nunca pasa «sin verificar nada».

## Integración continua (`.github/workflows/calidad.yml`)

Desde el Parcial 3 la tubería tiene cinco etapas con puertas: descubrir (servicio real o
simulador), reglas, calidad y contrato en paralelo → imágenes (trivy y publicación por SHA) → kind
(las 12 verificaciones, carga y caos). Qué corre cada una y cuándo se detiene está en
[`docs/TUBERIA.md`](../docs/TUBERIA.md).

### Umbral de cobertura: 80 % de RAMAS (antes 70 % de líneas)

- **Ramas y no líneas:** un `if` con una sola de sus dos salidas probada cuenta como línea cubierta,
  pero como rama a medias. El Parcial 3 pide ramas y presentar líneas como ramas anula la nota.
- **80 %** es el piso del enunciado para cada servicio. No subí a 100 %: obliga a probar ramas
  triviales (registros, `__repr__`) y premia pruebas que no verifican nada.
- Hoy: ms-confiabilidad **95,88 %**, simuladores **98,90 %**. Si un proyecto baja de 80 %, la etapa
  de calidad queda en rojo y no se construye ninguna imagen.

## Matriz de trazabilidad (requisito → prueba)

| Requisito (ficha / laboratorio) | Prueba |
|---|---|
| A10 · contrato de los 6 servicios en `contratos.yaml` | `contrato/test_contratos.py::test_contratos_yaml_cubre_los_seis_servicios` |
| A10 · la prueba detecta una ruta faltante | `contrato/test_contratos.py::test_detecta_ruta_faltante` |
| A10 · la prueba detecta un verbo faltante | `contrato/test_contratos.py::test_detecta_verbo_faltante` |
| A10 · `title` y `version` definidos | `contrato/test_contratos.py::test_detecta_title_y_version_vacios` |
| A01–A06 · cada servicio levantado publica sus rutas | `contrato/test_contratos.py::test_servicio_real_cumple_contrato[<servicio>]` |
| Los simuladores respetan el contrato | `contrato/test_contratos.py::test_simulador_cumple_contrato` |
| Lab 1 · salud 200 | `aceptacion/test_s1_inventario.py::test_salud_200` |
| Lab 1 · A02 alta de stock 201 | `aceptacion/test_s1_inventario.py::test_alta_de_stock_201` |
| Lab 1 · A02 reserva válida 201 con disponible 90 | `aceptacion/test_s1_inventario.py::test_reserva_valida_201_deja_disponible_90` |
| Lab 1 · A02 reserva excesiva 409 | `aceptacion/test_s1_inventario.py::test_reserva_excesiva_409` |
| Lab 1 · A02 SKU inexistente 404 | `aceptacion/test_s1_inventario.py::test_sku_inexistente_404` |
| Lab 2 · `/diagnostico` refleja el perfil | `aceptacion/test_s2_configuracion.py::test_diagnostico_refleja_el_perfil` |
| Lab 2 · configuración válida arranca (control) | `aceptacion/test_s2_configuracion.py::test_configuracion_valida_arranca` |
| Lab 2 · configuración inválida impide el arranque (`subprocess`) | `aceptacion/test_s2_configuracion.py::test_configuracion_invalida_impide_el_arranque` |
| Lab 2 · reserva excesiva con `sku`, `solicitado` y `disponible` | `aceptacion/test_s2_configuracion.py::test_reserva_excesiva_trae_sku_solicitado_y_disponible` |
| Lab 3 · A03 autorización 201 | `aceptacion/test_s3_pagos.py::test_autorizacion_201` |
| Lab 3 · A03 reintento con la misma `Idempotency-Key` | `aceptacion/test_s3_pagos.py::test_reintento_con_la_misma_idempotency_key_no_cobra_dos_veces` |
| Lab 3 · A03 unidades superiores al disponible 409 | `aceptacion/test_s3_pagos.py::test_unidades_superiores_al_disponible_409` |
| Lab 4 · A08 tres réplicas registradas y sanas | `aceptacion/test_s4_replicas.py::test_tres_replicas_registradas_y_sanas` |
| Lab 4 · A09 reparto no uniforme con pesos distintos (6:4:2) | `aceptacion/test_s4_replicas.py::test_reparto_no_es_uniforme_si_los_pesos_difieren` |
| Lab 4 · al detener una réplica el consumidor sigue con 200 | `aceptacion/test_s4_replicas.py::test_al_detener_una_replica_el_consumidor_sigue_respondiendo_200` |
| A10 · 503 en menos de 4 s con inventario caído (simulador) | `resiliencia/test_resiliencia.py::test_pagos_responde_503_en_menos_de_4s_si_inventario_cae` |
| A10 · 503 en menos de 4 s con `docker compose stop` (real) | `resiliencia/test_resiliencia.py::test_real_docker_compose_stop_inventario_da_503` |
| A10 · ningún `AsyncClient` por petición ni sin timeout | `resiliencia/test_resiliencia.py::test_ningun_servicio_del_repo_crea_async_client_mal` |
| A10 · el escáner detecta el error y acepta el uso correcto | `resiliencia/test_resiliencia.py::test_escaner_detecta_cliente_por_peticion_y_sin_timeout`, `test_escaner_acepta_cliente_en_lifespan_con_timeout` |

## Notas de diseño

- **SKU únicos** (`T-xxxxxxxx`): cada réplica de inventario tiene su propia memoria. Con SKU fijos, una prueba podría chocar con datos de otra o caer en otra réplica.
- **Reserva excesiva con 500 unidades:** supera las 100 disponibles, pero no el tope `reserva_maxima_unidades` (1000). Así el resultado es 409 y no 422.
- **`docker compose stop`** usa los nombres de las réplicas `ms-inventario-1/-2/-3` (variable `REPLICAS_INVENTARIO`), porque `ms-inventario` a secas no existe en compose.
- **Reparto 6:4:2:** con pesos 3/2/1 y 12 peticiones, cada réplica atiende en proporción a su peso.

## Parcial 2: contrato v2, seguridad, resiliencia y observabilidad

Todo corre **sin Keycloak ni docker**: los tokens salen de `helpers_jwt.py` (clave RSA que nace y muere con la prueba) y las fallas se simulan con `httpx.MockTransport`.

| Carpeta | Qué prueba |
|---|---|
| `contrato/` | `contratos.yaml` v2: rutas, verbos, **códigos de éxito** y **ámbitos** de los seis servicios |
| `seguridad/` | Matriz 401 / 403 / 2xx generada desde `ambitos` del contrato, tokens inválidos y revisión estática del código real |
| `resiliencia/` | Patrones de la semana 5 (`simuladores/resiliencia.py`): circuito, reintento y mamparo |
| `observabilidad/` | Registros con `request_id` y `trace_id`, sin datos prohibidos |

Cómo se salta lo que falta: las pruebas que leen el código real de un servicio (`seguridad/test_estatico.py`, `observabilidad/test_registros.py`) se saltan con un mensaje mientras ese servicio no tenga `app/seguridad.py` o `app/observabilidad.py`, y **se activan solas** cuando su dueño lo integra.

### Matriz de trazabilidad del Parcial 2 (semana → requisito → prueba)

| Semana | Requisito | Prueba |
|---|---|---|
| 1 | Contrato REST: ruta, verbo y **código** acordados (201, 204…) | `contrato/test_contratos.py::test_detecta_ruta_faltante`, `test_detecta_verbo_faltante`, `test_detecta_codigo_faltante` |
| 1 | Los seis servicios declaran sus rutas del Parcial 2 y `/health/live` y `/health/ready` | `contrato/test_contratos.py::test_cada_servicio_declara_rutas_p2_y_health_ready[<servicio>]` |
| 1–2 | Cada servicio levantado cumple el contrato v2 | `contrato/test_contratos.py::test_servicio_real_cumple_contrato[<servicio>]` |
| 4 | Las rutas de salud son públicas (Consul no lleva token) | `seguridad/test_matriz.py::test_las_rutas_de_salud_son_publicas[<servicio>]` |
| 5 | El reintento tiene tope (3 intentos) y solo se reintenta lo seguro | `resiliencia/test_patrones.py::test_el_reintento_tiene_tope_de_intentos`, `test_un_post_sin_idempotency_key_no_se_reintenta`, `test_reintento_se_recupera_si_la_dependencia_vuelve` |
| 5 | El circuito abre, falla rápido (< 1 s, sin llamar) y cierra | `resiliencia/test_patrones.py::test_el_circuito_abre_y_con_el_circuito_abierto_falla_rapido_sin_llamar`, `test_el_circuito_se_cierra_tras_el_reset_sin_esperar_30_segundos` |
| 5 | Un 4xx del negocio no abre el circuito | `resiliencia/test_patrones.py::test_un_404_del_negocio_no_abre_el_circuito` |
| 5 | Dependencia caída responde en menos de 4 s | `resiliencia/test_patrones.py::test_dependencia_caida_responde_en_menos_de_4_segundos_con_los_tiempos_reales_de_espera` |
| 5 | Mamparo lleno: 503 con `Retry-After` | `resiliencia/test_patrones.py::test_el_mamparo_rechaza_cuando_esta_lleno_y_se_libera_al_salir`, `test_mamparo_lleno_responde_503_con_retry_after` |
| 6 | Registros JSON con `request_id` (se respeta el recibido) y `trace_id` | `observabilidad/test_registros.py::test_los_registros_son_json_con_request_id_y_trace_id[<servicio>]` |
| 6 | Sin datos prohibidos (Ley 1581): censura en ejecución y revisión del código | `observabilidad/test_registros.py::test_los_datos_prohibidos_se_censuran[<servicio>]`, `test_ningun_print_ni_log_con_datos_prohibidos[<servicio>]` |
| 7 | Sin token → 401 con `WWW-Authenticate`; sin el ámbito → 403; con el ámbito → 2xx (una fila por operación) | `seguridad/test_matriz.py::test_sin_token_401_token_sin_ambito_403_con_ambito_2xx[<servicio>:<VERBO ruta>]` |
| 7 | Token expirado, audiencia o emisor erróneos, **HS256** y **`alg=none`** se rechazan | `seguridad/test_matriz.py::test_tokens_invalidos_responden_401[<defecto>-<servicio>]` |
| 7 | Todo ámbito del contrato existe y es del servicio; toda escritura exige uno | `seguridad/test_matriz.py::test_los_ambitos_del_contrato_son_validos_y_del_servicio`, `test_toda_escritura_exige_un_ambito` |
| 7 | RS256 fijado, `iss`, `aud` y `exp` obligatorios; sin `verify_signature=False` ni `X-Usuario`; sin secretos versionados | `seguridad/test_estatico.py::*` |

### Preguntas de sustentación (A10)

1. **¿Por qué probar `alg=none` y HS256 es seguridad y no un lujo?** Porque son los dos ataques clásicos a un JWT: un token sin firma, o firmado con la clave *pública* usada como secreto HMAC. Si el servicio acepta el algoritmo que declara el token, cualquiera puede fabricar un token «válido».
2. **¿Cómo se prueba un circuito sin esperar 30 s?** El tiempo de reinicio es un parámetro (`reset_segundos`): la prueba usa 0,05 s y un `asyncio.sleep(0.08)`. El comportamiento es el mismo; solo cambia la escala del tiempo.
3. **¿Qué umbral de cobertura?** En el Parcial 2 era 70 % de líneas; desde el Parcial 3 es 80 % de **ramas** (ver arriba): cubre los caminos de negocio sin obligar a probar líneas triviales, y con 100 % se premian pruebas que no verifican nada.

## Parcial 3: contrato transversal, carga, caos e integración en kind

| Archivo | Qué prueba |
|---|---|
| `contrato/test_openapi_seis_servicios.py` | **Schemathesis** sobre los seis `openapi.json` (los cinco simuladores y el ms-confiabilidad real), en memoria y sin red: genera peticiones válidas e inválidas para cada ruta y aplica siete chequeos (sin 5xx, códigos y esquemas documentados, cabeceras, rechazo de datos inválidos y 401 sin token). 25 ejemplos por ruta con `derandomize=True`: lo que falla en la CI falla igual en local |
| `contrato/test_pact_pedidos_inventario.py` | **Pact V4** entre pedidos (consumidor) e inventario (proveedor): el código real del simulador de pedidos deja escrito lo que usa (4 interacciones), inventario lo cumple, y con `disponible` → `stock` el verificador falla |
| `contrato/pacts/ms-pedidos-ms-inventario.json` | El contrato generado; se versiona y la CI lo publica como artefacto |
| `carga/locustfile.py` | Usuarios *Comprador* (catálogo, ficha y compra) y *Operador* (disponibilidad y escenarios) para `make carga`, `make caos` y la verificación 12 |
| `simuladores/sistema/` | Los simuladores que se despliegan en kind mientras llegan los servicios reales, con sus propias 88 pruebas |
| `../scripts/e2e-k8s.sh`, `carga.sh`, `caos.sh` | Las 12 verificaciones de integración, Locust dentro de la red de kind y los tres experimentos de caos |

### Cómo ejecutar

```bash
cd tests
uv sync --frozen
uv run pytest -q -p no:randomly      # todo en orden fijo
uv run pytest -q -p randomly         # todo en orden aleatorio: tiene que dar lo mismo
uv run pytest -q contrato/test_pact_pedidos_inventario.py     # solo Pact
uv run pytest -q contrato/test_openapi_seis_servicios.py      # solo Schemathesis
```

Las pruebas del Parcial 2 que leen el código real de un servicio siguen saltándose con un mensaje
mientras su dueño no lo integre: se activan solas cuando llega. Salidas completas en
[`docs/evidencias/p3/contrato.txt`](../docs/evidencias/p3/contrato.txt).

### Matriz de trazabilidad del Parcial 3 (criterio de A10 → prueba → evidencia)

| Criterio | Requisito | Dónde se prueba | Evidencia |
|---|---|---|---|
| F1 | Seis imágenes con caché de capas, etiquetadas por SHA, publicadas, nunca `latest` | etapa «imágenes» de `calidad.yml`; paso «Ninguna imagen con latest» | resumen de la corrida; `ghcr.io/carlithoswilches/<servicio>:<sha>` |
| F2 | kind en Actions, despliegue y `scripts/e2e-k8s.sh`; falla si una sonda no pasa a listo | etapa «kind»: `make desplegar` (cada `rollout status` con tiempo límite) y `make e2e` | artefacto `informes-carga-caos-e2e`; [`e2e.txt`](../docs/evidencias/p3/e2e.txt) |
| F3 | Schemathesis sobre los seis `openapi.json` | `test_openapi_seis_servicios.py::test_<servicio>_cumple_su_openapi` (6 pruebas, 76 subcasos) | [`contrato.txt`](../docs/evidencias/p3/contrato.txt) |
| F3 | Pact entre pedidos e inventario | `test_pedidos_deja_escrito_lo_que_necesita_de_inventario`, `test_inventario_cumple_el_contrato_de_pedidos` | [`contrato.txt`](../docs/evidencias/p3/contrato.txt) |
| F3 · F5 | Roto a propósito, el flujo falla antes de desplegar | `test_si_inventario_renombra_disponible_a_stock_el_contrato_falla` y el paso de la CI «Romper el contrato a propósito» | [`contrato.txt`](../docs/evidencias/p3/contrato.txt) |
| F4 | ruff, mypy, bandit, pip-audit, trivy y ramas ≥ 80 % por servicio | etapas «calidad» (por proyecto) e «imágenes» | [`calidad.txt`](../docs/evidencias/p3/calidad.txt), [`imagenes.txt`](../docs/evidencias/p3/imagenes.txt) |
| F5 | Informes de carga y de caos como artefactos | etapa «kind»: `make carga` y `make caos` | [`carga.txt`](../docs/evidencias/p3/carga.txt), [`caos.md`](../docs/evidencias/p3/caos.md) |
| F5 | Prueba del circuito | `simuladores/sistema/pruebas`: circuitos de pedidos y del BFF con reloj falso; verificación 10 en kind | [`e2e.txt`](../docs/evidencias/p3/e2e.txt) |
| F6 | Documento de la tubería y ADR «contrato frente a extremo a extremo» | [`docs/TUBERIA.md`](../docs/TUBERIA.md), [ADR-0011](../docs/adr/0011-contrato-frente-a-extremo-a-extremo.md) | — |

### Preguntas de sustentación y cambio en vivo (Parcial 3)

Las tres preguntas de la ficha (la tubería de los cuarenta minutos, por qué solo tres o cuatro
recorridos E2E y qué hacer con una prueba intermitente) están respondidas en
[`docs/TUBERIA.md` §5](../docs/TUBERIA.md#5-preguntas-de-la-sustentación), y el cambio en vivo
(romper `disponible` → `stock` y ver la tubería en rojo antes de desplegar) en el §6.
