# ms-confiabilidad · MercadoAndino v2

**Estudiante:** Carlos Andrés Wilches Guerra · **Acción:** A06 · **Puerto:** 8005 · **Prefijo de configuración:** `CONFIABILIDAD_`

Servicio **core** que (1) calcula disponibilidad, MTBF, presupuesto de error y latencia (Parcial 1) y (2) guarda **escenarios** de disponibilidad con CRUD completo, para comparar ideas como «¿y si pagos tuviera dos réplicas?» (Parcial 2).

## Cómo ejecutarlo

```bash
uv sync
uv run pytest -q                                              # 95 pruebas, sin Keycloak ni red
CONFIABILIDAD_ENTORNO=local CONFIABILIDAD_SEGURIDAD_ACTIVA=false uv run uvicorn app.main:app --port 8005
```

Para probarlo **con la seguridad activa y sin docker** (emula el JWKS y los tokens de Keycloak):

```bash
uv run python scripts/jwks_local.py                           # terminal 1
CONFIABILIDAD_ENTORNO=dev uv run uvicorn app.main:app --port 8005   # terminal 2
bash scripts/evidencia.sh                                     # terminal 3: los curl de abajo
```

## Arquitectura (capas de la semana 2)

| Capa | Archivo | Responsabilidad |
|---|---|---|
| Rutas | `app/rutas/` | Traducen HTTP ↔ servicio. Sin lógica |
| Servicios | `app/servicios/` | Casos de uso. **No importa FastAPI** |
| Dominio | `app/dominio/` | Fórmulas puras (`calculos.py`) y modelos planos |
| Repositorios | `app/repositorios/` | `base.py` (Protocol), `memoria.py`, `sql.py` y la fábrica `__init__.py` |
| Seguridad | `app/seguridad.py`, `app/dependencias.py` | Valida JWT RS256 y fabrica `requiere_ambito` |
| Observabilidad | `app/observabilidad.py`, `app/metricas.py` | Registros JSON, trazas y métricas |
| Ensamblado | `app/main.py` | Conecta todo y traduce errores de dominio a HTTP |

## Contrato

| Método | Ruta | Éxito | Errores | Ámbito |
|---|---|---|---|---|
| POST | `/api/v1/escenarios` | 201 + `Location` + resultado | 409, 422, 503 | `confiabilidad:escribir` |
| GET | `/api/v1/escenarios?limite=&desplazamiento=` | 200 + `X-Total-Count` | 422 | `confiabilidad:leer` |
| GET | `/api/v1/escenarios/{id}` | 200 | 404 | `confiabilidad:leer` |
| PUT | `/api/v1/escenarios/{id}` | 200 (recalcula) | 404, 409, 422, 503 | `confiabilidad:escribir` |
| PATCH | `/api/v1/escenarios/{id}` (`slo` y/o `replicas`) | 200 (recalcula) | 404, 422, 503 | `confiabilidad:escribir` |
| DELETE | `/api/v1/escenarios/{id}` | 204 (borrado físico) | 404 | `confiabilidad:escribir` |
| POST/GET | `/api/v1/disponibilidad/…`, `/mtbf/serie`, `/presupuesto-error`, `/latencia/…` | 200 (Parcial 1) | 422 | `confiabilidad:leer` |
| GET | `/health`, `/health/live`, `/health/ready`, `/diagnostico`, `/metrics` | 200 (`ready` da 503 si la base falla) | — | público |

El resultado de un escenario trae `disponibilidad_total`, `indisponibilidad_minutos_mes`, `presupuesto_minutos` y `cumple_slo`. Cada servicio aporta `A efectiva = 1 − (1 − A)^replicas` y la cadena es el producto.

**¿Por qué DELETE físico aquí y lógico en `ms-catalogo`?** Un escenario es un cálculo que se puede rehacer; un producto es un hecho de negocio (aparece en pedidos viejos) y no se puede perder.

## Ámbitos de seguridad

| Ámbito | Rutas que protege | Qué pasa sin él |
|---|---|---|
| `confiabilidad:leer` | GET de escenarios y **todos** los cálculos | 403 |
| `confiabilidad:escribir` | POST, PUT, PATCH y DELETE de escenarios | 403 |

Sin cabecera `Authorization` o con token malo (firma, `exp`, `aud`, `iss`, HS256, `alg=none`) → **401** con `WWW-Authenticate: Bearer`. El algoritmo se fija a `RS256` en el código. El `sub` del token queda en `creado_por` y en el registro de cada escritura. No se versiona ninguna clave ni credencial.

## Persistencia

`CONFIABILIDAD_TIPO_REPOSITORIO=sql` (defecto) usa SQLModel sobre SQLite (`./data/confiabilidad.db`); `memoria` solo en pruebas. La fábrica `crear_repositorio` es lo único que cambia: el servicio no se entera. Los datos sobreviven al reinicio (ver evidencias). En Docker conviene montar `./data` como volumen.

## Resiliencia

Servicio core sin llamadas salientes: no necesita reintento ni cortocircuito (esos son de pagos, pedidos y BFF). Aplica:

| Patrón | Dónde | Qué ve el cliente |
|---|---|---|
| Mamparo (semáforo, `CONFIABILIDAD_MAMPARO_MAX_CONCURRENTES`) | POST, PUT y PATCH de escenarios | Lleno → **503 + `Retry-After: 1`** al instante. Las lecturas no se afectan |
| `/health/ready` | Toca la base | Base caída → 503 y Consul saca la réplica del pool |
| Registro en Consul | `app/descubrimiento.py` (si hay `CONFIABILIDAD_CONSUL_URL`) | Anuncia la comprobación de **readiness**, no la de vida |

## Observabilidad

| Señal | Qué emite | Dónde verla |
|---|---|---|
| Registros | JSON con `servicio`, `request_id`, `trace_id`, `span_id`; datos prohibidos censurados | `docker compose logs ms-confiabilidad` / Loki |
| Trazas | tramo manual `confiabilidad.calcular` y la traza del llamador continúa (`traceparent`) | Tempo (Grafana) |
| Métricas | `confiabilidad_escenarios_calculados_total`, `confiabilidad_calculo_duracion_segundos`, `confiabilidad_escenarios_guardados` | `/metrics` / Prometheus |

Atributo de las métricas: solo `operacion` (crear, reemplazar, actualizar, consultar). Nunca ids ni nombres.

### SLI y SLO

- **SLI de disponibilidad:** proporción de peticiones sin 5xx sobre el total.
- **SLO:** 99,5 % en 30 días → presupuesto de error = (1 − 0,995) × 43 200 = **216 min**. Lo consumen caídas de la base, despliegues fallidos y los 503 del mamparo.
- **SLI de latencia:** el 95 % de las lecturas (GET) en menos de 300 ms.
- Los SLO de los seis servicios están en [`docs/DISPONIBILIDAD.md`](../../docs/DISPONIBILIDAD.md) §7.

## Configuración

Ver `.env.example`. Un valor inválido impide el arranque (fallo temprano), y `seguridad_activa=false` solo se acepta en `local` y `test`.

| Variable (`CONFIABILIDAD_…`) | Defecto | Regla |
|---|---|---|
| `ENTORNO` | `local` | `local`, `dev`, `test`, `prod` |
| `NIVEL_LOG` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `DOCS_HABILITADA` | `true` | `false` oculta `/docs` |
| `MINUTOS_MES_DEFECTO` | `43200` | ≥ 1 |
| `DECIMALES_PORCENTAJE` | `4` | 0 a 10 |
| `TIPO_REPOSITORIO` | `sql` | `memoria` o `sql` |
| `URL_BD` | `sqlite:///./data/confiabilidad.db` | cadena de conexión |
| `PAGINA_TAMANO_MAXIMO` | `100` | 1 a 200 (más → 422) |
| `SEGURIDAD_ACTIVA` | `true` | `false` solo en local/test |
| `JWKS_URL`, `EMISOR`, `AUDIENCIA` | los del realm | nunca fijos en el código |
| `MAMPARO_MAX_CONCURRENTES` | `20` | ≥ 1 |
| `OTLP_ENDPOINT` | `http://localhost:4317` | Collector de OpenTelemetry |
| `CONSUL_URL` | vacío | vacío = no se registra |

## Evidencias

Salidas reales en `docs/evidencias/ms-confiabilidad/`: `curl.txt` (401, 403, 201, 409, 422, 200, 204, 404), `persistencia.txt` (reinicio), `traza.txt` (tramo manual dentro de la traza del llamador), `logs.txt` y `pytest.txt`.

## Cambio en vivo (sustentación)

Sin recompilar ni tocar otros servicios:

```bash
curl -X PATCH localhost:8005/api/v1/escenarios/1 -H "Authorization: Bearer $T" -H Content-Type:application/json -d '{"slo":0.999}'   # cambia cumple_slo
CONFIABILIDAD_DECIMALES_PORCENTAJE=2 uv run uvicorn app.main:app --port 8005                                                          # porcentaje con 2 decimales
```

## Preguntas de sustentación preparadas

1. **¿DELETE físico aquí y lógico en catálogo?** Porque un escenario es un cálculo reproducible y un producto es historia de negocio.
2. **Cinco servicios al 99,9 % y dos réplicas de pagos:** la indisponibilidad baja de ≈215,57 a ≈172,58 min/mes. Las réplicas ayudan más que bajar el MTTR a la mitad, pero solo si las fallas son independientes.
3. **SLO 99,5 % en 30 días:** 216 min de presupuesto, que consumen caídas de la base, despliegues y 503 del mamparo.
