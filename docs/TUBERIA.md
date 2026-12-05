# La tubería de MercadoAndino · A10 (Parcial 3)

Autor: Carlos Andrés Wilches Guerra · Archivo: [`.github/workflows/calidad.yml`](../.github/workflows/calidad.yml)

Esta tubería decide si el sistema se despliega. La escribí pensando en la pregunta de la semana 9:
**¿qué le faltaba a una tubería que desplegó un cambio que dejó a pedidos devolviendo 500 durante
cuarenta minutos?** La respuesta corta está en la [sección 5](#5-preguntas-de-la-sustentación) y la
decisión de fondo en la [ADR-0011 «contrato frente a extremo a extremo»](adr/0011-contrato-frente-a-extremo-a-extremo.md).

## 1. Etapas

```mermaid
flowchart LR
    E([push · PR a main · 2:00 a. m. · a mano]) --> R
    E --> Q
    E --> K
    Q["0 · descubrir<br/>¿servicio real o simulador?"] --> C
    Q --> I
    R["0 · reglas<br/>verificadores del docente<br/>nunca latest · índice de ADR"]
    C["1 · calidad ×2<br/>ruff · mypy · bandit · pip-audit<br/>pytest ramas ≥ 80 % en dos órdenes"]
    K["1 · contrato<br/>Schemathesis ×6 · Pact<br/>ruptura a propósito"]
    R --> I
    C --> I
    K --> I
    I["2 · imágenes ×7<br/>buildx con caché · uid 10001 · menos de 250 MB<br/>trivy CRITICAL/HIGH · ghcr.io por SHA"]
    I -->|solo PR, main, noche o a mano| D
    D["3 · kind<br/>make cluster · make desplegar<br/>12 verificaciones · carga · caos"]
    D --> A[("artefactos<br/>e2e · Locust · caos · estado")]
```

Una etapa empieza solo si TODAS las que la preceden pasaron (`needs`). Dentro de una matriz uso
`fail-fast: false`: si fallan dos servicios se ven los dos errores, pero la etapa siguiente no
arranca. Un push nuevo a la misma rama cancela la corrida vieja (`concurrency`). Todos los pasos
corren con `bash -eo pipefail`, así que un error en medio de una tubería de comandos no se pierde.

## 2. Qué hace cada etapa y cuándo se detiene

| Etapa | Qué corre | Se detiene si... | Tiempo |
|---|---|---|---|
| **0 · descubrir** | La regla del Makefile: si `servicios/<svc>/k8s/kustomization.yaml` existe, el servicio es real y entra a las matrices de calidad e imágenes con su carpeta; si no, entra su simulador. Cuando un compañero integra su servicio, la tubería lo prueba, lo escanea y lo despliega sin tocar el YAML | no se detiene: solo arma las matrices | 10 s |
| **0 · reglas** | `scripts/reglas_docente.sh`, que corre los dos verificadores del docente (`verificar_estructura.sh` y `verificar_parcial2.sh`); además, que ninguna capa `app/servicios/` importe FastAPI, que ninguna imagen use `latest` o vaya sin versión, que cada ADR esté en el índice | un error global de un verificador (un `.env` versionado, una credencial escrita en el código), un error de un servicio que se despliega, una imagen sin versión, una ADR sin enlazar. El error de un servicio que todavía no se despliega sale como **aviso** con su nombre: esa carpeta no se construye, la reemplaza su simulador (hoy: ms-catalogo, con 7 pruebas de las 8 que pide `verificar_parcial2.sh`) | 4 s |
| **1 · calidad** (una por proyecto que se despliega: ms-confiabilidad y simuladores) | `uv sync --frozen`, `ruff check` y `ruff format --check`, `mypy`, `bandit`, `pip-audit`, pytest en orden fijo con cobertura de **ramas** y luego en orden aleatorio | **un solo hallazgo** de cualquier herramienta, una prueba roja, cobertura de ramas menor a 80 %, o un resultado distinto entre los dos órdenes | 1 min 18 s (ms-confiabilidad) y 49 s (simuladores), en paralelo |
| **1 · contrato** | Schemathesis sobre los seis `openapi.json`, Pact pedidos → inventario (consumidor y proveedor), y la **ruptura a propósito**: renombra `disponible` → `stock` en inventario y exige que Pact falle | una ruta responde algo que su contrato no dice (código, esquema, 5xx, acepta datos inválidos, responde sin token), inventario no cumple lo que pedidos usa, **o la ruptura a propósito NO falla** | 1 min 3 s |
| **2 · imágenes** (siete: ms-confiabilidad, cinco simuladores y keycloak-sim) | `docker/build-push-action` con caché de capas de GitHub, revisión de uid y tamaño, `docker history` al resumen, **trivy** con severidad CRITICAL y HIGH (solo las que tienen arreglo), publicación en `ghcr.io/<dueño>/<servicio>:<sha>` | la imagen no construye, corre con un uid distinto de 10001, pesa 250 MB o más, o trivy encuentra una CVE crítica o alta con arreglo. Nada se publica | de 1 min 8 s a 1 min 39 s por imagen, con caché; 2 min 34 s la etapa |
| **3 · kind** | crea el clúster, carga las MISMAS imágenes escaneadas, `make desplegar CONSTRUIR=no`, `make e2e`, `make carga USUARIOS=50 DURACION=60s`, `make caos`, y publica los informes | algún Deployment no queda con todas sus réplicas listas antes del tiempo límite de `rollout status` (una sonda que nunca pasa a listo detiene aquí), o alguna de las 12 verificaciones falla (incluida la 12: p95 de la carga mayor que 300 ms o éxito menor que 99,5 %) | 10 min 30 s |

Los tiempos son los de la corrida completa del 5 de diciembre de 2026, lanzada a mano sobre `db6bc67`
([run 47539229243](https://github.com/carlithoswilches/aplicaciones_nube_noche/actions/runs/47539229243)):
**14 min 57 s** de punta a punta y los 13 trabajos en verde. En kind, las 12 verificaciones aprobadas,
la carga corta con p95 de 18 ms y los tres experimentos de caos con su hipótesis confirmada.

La carga larga y el caos **informan pero no detienen**: sus números se interpretan (hipótesis,
observación, conclusión) y quedan como artefacto `informes-carga-caos-e2e` por 30 días. La que sí
detiene es la carga corta de la verificación 12, que corre con `ESTRICTO=1`.

## 3. Cuándo corre cada cosa

| Evento | reglas, calidad y contrato | imágenes | kind |
|---|---|---|---|
| Push a cualquier rama | sí | sí, se publica por SHA | no (sería media hora por cada push) |
| Pull Request hacia main | sí | sí, **sin publicar** (un PR de un fork no recibe permisos de escritura) | sí |
| Push a main (fusión) | sí | sí | sí |
| Cada noche, 2:00 a. m. de Bogotá | sí | sí | sí: aparecen las CVE nuevas y lo que se rompió sin que nadie tocara el código |
| A mano (`workflow_dispatch`) | sí | sí | sí |

## 4. Artefactos que deja

| Artefacto | Contenido | Dura |
|---|---|---|
| `contrato-pact` | `tests/contrato/pacts/ms-pedidos-ms-inventario.json` (lo que pedidos usa de inventario) | 30 días |
| `imagen-<servicio>` | La imagen escaneada, guardada con `docker save`, para que kind use exactamente esa | 1 día |
| `informes-carga-caos-e2e` | `e2e.txt`, informe HTML y CSV de Locust con p50/p95/p99, `carga_resumen.txt`, `caos.md` con los tres experimentos, `estado-cluster.txt` | 30 días |
| Resumen de la corrida | cobertura de ramas de cada proyecto, cada imagen con uid, tamaño y `docker history`, resumen de carga y caos | con la corrida |

## 5. Preguntas de la sustentación

**¿Qué le faltaba a la tubería que dejó a pedidos con 500 durante cuarenta minutos?** Tres cosas, y
este flujo tiene las tres:

1. **Un contrato entre consumidor y proveedor que se revise ANTES de construir.** El caso típico es
   que inventario cambia lo que responde, sus propias pruebas siguen verdes porque también las
   cambió, y el que se rompe es pedidos. Aquí Pact guarda lo que pedidos usa y se lo exige a
   inventario en la etapa 1; si no cumple, no se construye ninguna imagen.
2. **Un despliegue que se detiene solo.** `maxUnavailable: 0`, sondas de «listo» y `rollout status`
   con tiempo límite: una versión que no queda lista no reemplaza a la vieja.
3. **Una verificación después de desplegar con reversión.** Las verificaciones 7 y 8 prueban la
   actualización progresiva con carga (cero 5xx) y `rollout undo`. Cuarenta minutos es lo que tarda
   una persona en darse cuenta; la verificación lo ve en segundos.

Además, el simulador de pedidos ya no responde 500 cuando inventario le contesta algo fuera de
contrato: responde 502 y lo registra como `RespuestaFueraDeContrato`, así se sabe a quién mirar.

**¿Por qué solo tres o cuatro recorridos son de extremo a extremo y cuándo se ejecutan?** Porque
un E2E necesita el clúster entero (10 min 30 s en la corrida medida, contra 1 min del contrato), depende de tiempos de red y de arranque, y cuando
falla no dice dónde. Si cada caso fuera E2E, la tubería sería lenta e intermitente y la gente
aprendería a ignorar el rojo. Los recorridos críticos son: **compra por el perímetro con token**
(verificación 5), **seguridad 401/403** (6), **actualización progresiva y reversión con carga**
(7 y 8) y **caída de una dependencia con 503 rápido** (10). Lo demás lo cubren el contrato (cada
push, en minutos) y las pruebas de integración de cada proyecto. Corren en los PR hacia main, en
main, cada noche y a mano (sección 3).

**¿Qué hace con una prueba intermitente?** No se deja en verde ni se reintenta hasta que pase
([ADR-0012](adr/0012-tuberia-con-puertas-y-pruebas-intermitentes.md)):

1. Se reproduce: toda suite corre en orden fijo y en orden aleatorio (`-p randomly`, que imprime
   la semilla para repetir el mismo orden con `-p randomly --randomly-seed=<semilla>`).
2. Se elimina la causa: reloj inyectado en vez de `sleep`, semilla fija (Hypothesis con
   `derandomize=True`), datos aislados (un sistema en memoria nuevo por prueba, SKU únicos) y esperas
   por condición con tiempo límite.
3. Si no se puede arreglar el mismo día, se borra y se abre un issue con el riesgo que queda sin
   cubrir. Una prueba que a veces falla enseña a ignorar el rojo, y eso es peor que no tenerla.

## 6. Cambio en vivo: romper el contrato

Lo que pide la ficha de A10: renombrar `disponible` → `stock` y mostrar que el flujo falla antes
de desplegar. En una rama de prueba:

```bash
git switch -c demo/romper-contrato
sed -i 's/disponible/stock/g' tests/simuladores/sistema/simulador/inventario.py   # el mismo cambio que hace la CI
git commit -am "demo: inventario responde stock en vez de disponible"
git push -u origin demo/romper-contrato
```

En Actions, la etapa **contrato** sale en rojo (y la de calidad de los simuladores también, porque
sus pruebas leen `disponible`); **imágenes** y **kind** quedan sin correr. El verificador de Pact
dice exactamente qué se rompió:

```text
1.1) has a matching body
       $ -> Actual map is missing the following keys: disponible
```

Sin esperar a la CI, lo mismo en local: `cd tests && uv run pytest -q contrato/test_pact_pedidos_inventario.py`.
Y la CI lo prueba sola en cada corrida: el paso «Romper el contrato a propósito» hace el cambio,
exige que la verificación falle y lo deshace (si la verificación pasara, la etapa queda en rojo).

## 7. Cómo correr cada etapa en local

```bash
# 0 · reglas (los verificadores del docente, con la regla de avisos de arriba)
bash scripts/reglas_docente.sh

# 1 · calidad (igual en tests/simuladores/sistema con el paquete simulador)
cd servicios/ms-confiabilidad
uv sync --frozen
uv run ruff check . && uv run ruff format --check . && uv run mypy app && uv run bandit -q -r app && uv run pip-audit
uv run pytest -q -p no:randomly --cov=app --cov-branch --cov-fail-under=80
uv run pytest -q -p randomly

# 1 · contrato
cd tests && uv sync --frozen && uv run pytest -q -p no:randomly && uv run pytest -q -p randomly

# 2 · imágenes + trivy
make imagen
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:0.77.0 image \
  --severity CRITICAL,HIGH --ignore-unfixed --exit-code 1 mercadoandino/ms-pedidos:1.0.0

# 3 · kind
make cluster && make desplegar && make e2e && make carga && make caos
```

En Windows con Smart App Control (bloquea las DLL sin firma de algunas ruedas), `make
probar-contenedor` corre las tres suites dentro de un contenedor Linux con la misma versión de uv.
