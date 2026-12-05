# Aplicaciones en la Nube (noche) · Parcial del Corte 1 · MercadoAndino

**Asignatura:** Lenguajes de Programación para Aplicaciones de Nube (código 1534, periodo VII)
**Programa:** Tecnología en Desarrollo de Software y Aplicativos Móviles · Politécnico Internacional I.E.S.
**Docente:** Edgar Humberto Angel Millán
**Alcance:** semanas 1 a 4 de las presentaciones del curso
**Valor:** Corte 1 · 15 % de la nota total
**Entrega:** **martes 10 de noviembre de 2026, 21:00 (hora de Bogotá, UTC-5)**

> Este repositorio reemplaza al README anterior del repositorio. Aquí vive **todo** el parcial: el enunciado, los contratos de las APIs, la rúbrica, la ruleta de asignación y, cuando ustedes entreguen, el código.

## Proyecto final (Parcial 3) · de cero a clúster con tres comandos

Probado el 5 de diciembre de 2026 en Windows 11 con Git Bash; en Linux y macOS los comandos son
los mismos. Si algo de esta sección no funciona tal cual, es un error de la documentación.

**1. Requisitos** (versiones con las que se probó)

| Herramienta | Versión | Para qué |
|---|---|---|
| Docker Desktop o Docker Engine | 29.10 | construir las imágenes y correr el nodo de kind |
| kind | v0.33.0 | el clúster local con Kubernetes 1.36 (`kindest/node:v1.36.4`) |
| kubectl | 1.36 | hablar con el clúster |
| GNU Make y bash | Make 4.4 · en Windows, **Git Bash** (PowerShell no entiende las recetas) | el `Makefile` |
| uv | 0.13.7 (opcional) | correr las pruebas fuera de un contenedor |

**2. Levantar todo**

```bash
git clone https://github.com/cleangel196809/aplicaciones_nube_noche.git
cd aplicaciones_nube_noche
make cluster      # crea el clúster kind "andino"; el perímetro queda en http://127.0.0.1:8080   (32 s)
make desplegar    # construye las 7 imágenes, las carga en kind, genera los secretos y despliega todo   (82 s)
make e2e          # las 12 verificaciones de integración; debe terminar en «Aprobadas: 12/12»   (3 min)
```

Los tiempos son los del ensayo desde cero del 5 de diciembre ([ensayo.txt](docs/evidencias/p3/ensayo.txt)),
con las imágenes base ya descargadas; la primera vez `make desplegar` tarda más porque las baja.

No hay que crear ningún `.env` ni escribir contraseñas: `make desplegar` genera cada secreto en el
clúster en ese momento ([ADR-0009](docs/adr/0009-secretos-generados-al-desplegar.md)).

**3. Probarlo a mano**

```bash
curl -s "http://127.0.0.1:8080/bff/v1/catalogo?categoria=bebidas"     # público
TOKEN=$(bash scripts/token.sh cliente)    # token de ana.cliente; la clave se lee del Secret, no de un archivo
curl -s -X POST http://127.0.0.1:8080/bff/v1/compras \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -H "Idempotency-Key: prueba-1" \
  -d '{"sku":"CAF-001","unidades":1,"medio_pago":"tarjeta"}'          # 201 con "estado":"CONFIRMADO"
make estado       # Deployments, pods, Services, HPA y PDB del namespace mercadoandino
```

**4. Medir y limpiar**

```bash
make probar       # pruebas con cobertura de ramas (Windows con Smart App Control: make probar-contenedor)
make carga        # Locust, 200 usuarios por 3 minutos: p50, p95 y p99 frente al SLO en reportes/carga_resumen.txt
make caos         # tres experimentos (5 min) con hipótesis, inyección, observación y conclusión en reportes/caos.md
make limpiar      # borra el clúster
```

En el ensayo: 18 323 peticiones, 0 fallas, p50 11 ms, p95 40 ms y p99 120 ms frente al SLO de
300 ms ([carga.txt](docs/evidencias/p3/carga.txt)), y los tres experimentos de caos confirmaron su
hipótesis ([caos.md](docs/evidencias/p3/caos.md)).

**Qué se despliega.** Si `servicios/<svc>/k8s/kustomization.yaml` existe, `make desplegar` usa el
servicio real; si no, su simulador, que cumple el mismo contrato
([ADR-0004](docs/adr/0004-simuladores-para-lo-que-falta.md)). Hoy: ms-confiabilidad es real (A06, con
su PostgreSQL); ms-catalogo, ms-inventario, ms-pedidos, ms-pagos, bff-web y Keycloak son simuladores
de `tests/simuladores/sistema`. Alrededor: Traefik (perímetro), OpenTelemetry Collector y Tempo
(trazas) y metrics-server (HPA). Todo en el namespace `mercadoandino`, con Pod Security `restricted`.

**Si algo falla**

| Síntoma | Causa y arreglo |
|---|---|
| `make: command not found` o errores raros de sintaxis | Se está usando PowerShell: abrir Git Bash |
| `make cluster` no puede publicar el puerto 8080 | Otro programa usa el 8080: cerrarlo, o cambiar `hostPort` en `k8s/kind.yaml` |
| Pods en `Pending` | Docker tiene poca memoria asignada: subirla en Docker Desktop → Settings → Resources |
| La verificación 3 falla (imagen) | Se construyó con otra receta: `make desplegar` reconstruye y vuelve a cargar todo |
| `scripts/token.sh` responde 401 | El clúster se recreó y el token es viejo: pedir uno nuevo (duran 5 minutos) |

**Documentos del Parcial 3**

| Documento | Qué tiene |
|---|---|
| [`docs/TUBERIA.md`](docs/TUBERIA.md) | La tubería de CI: diagrama de etapas y criterio de parada de cada una (A10) |
| [`docs/adr/`](docs/adr/README.md) | Las ADR numeradas del grupo, con su índice |
| [`docs/PRODUCCION.md`](docs/PRODUCCION.md) | Lista de verificación de producción con evidencia por casilla y deuda técnica |
| [`docs/arquitectura/c4-despliegue-y-amenazas.md`](docs/arquitectura/c4-despliegue-y-amenazas.md) | C4 (contexto, contenedores y despliegue en Kubernetes) y modelo de amenazas |
| [`docs/DISPONIBILIDAD.md`](docs/DISPONIBILIDAD.md) | Disponibilidad calculada y medida (A06) |
| [`tests/README.md`](tests/README.md) | Las pruebas transversales, el contrato y su matriz de trazabilidad (A10) |
| [`servicios/ms-confiabilidad/README.md`](servicios/ms-confiabilidad/README.md) | ms-confiabilidad: imagen, manifiestos, pruebas, carga y caos (A06) |

## Qué se construye

La plataforma **MercadoAndino**, el caso guía del curso, como un conjunto de microservicios FastAPI que se descubren por Consul, se balancean del lado del cliente y se despliegan con Docker Compose:

```
Cliente ─► bff-web :8080 (API) ─► ms-pedidos :8003 (compuesto) ─► ms-catalogo   :8001 (core)
                                                               ├─► ms-inventario :8002 / 8012 / 8022 (core, 3 réplicas)
                                                               └─► ms-pagos      :8004 (core)
                 ms-confiabilidad :8005 (core, calculadora de disponibilidad y MTBF)
                 Consul :8500 (registro) · config-repo (configuración por perfil, en Git)
```

El `gateway :8000` pertenece a la semana 7 y **no** se construye en este parcial.

## Cómo se reparte el trabajo

Hay **12 acciones** (A01 a A12): seis APIs y seis tareas de plataforma, calidad y documentación. Se agrupan en **6 paquetes de 2 acciones con la misma carga (7 puntos de dificultad)** y se asignan a los 6 estudiantes con la **ruleta** (`ruleta/index.html`). Cada estudiante responde por sus dos acciones y las sustenta.

| Paquete | Acciones | Carga |
|---|---|---|
| P1 | A04 `ms-pedidos` (5) + A07 `config-repo` (2) | 7 |
| P2 | A03 `ms-pagos` (4) + A11 Arquitectura C4/UML/ADR (3) | 7 |
| P3 | A02 `ms-inventario` (3) + A08 Consul y descubrimiento (4) | 7 |
| P4 | A01 `ms-catalogo` (3) + A12 Integración E2E y Docker Compose (4) | 7 |
| P5 | A05 `bff-web` (3) + A09 Balanceador de carga (4) | 7 |
| P6 | A06 `ms-confiabilidad` (3) + A10 Pruebas y CI (4) | 7 |

El resultado del sorteo se registra en [`docs/ASIGNACIONES.md`](docs/ASIGNACIONES.md).

## Mapa del repositorio

| Ruta | Contenido |
|---|---|
| [`docs/ENUNCIADO.md`](docs/ENUNCIADO.md) | Enunciado completo, alcance temático y fechas (versión Word: [`docs/Parcial_Corte1_MercadoAndino.docx`](docs/Parcial_Corte1_MercadoAndino.docx)) |
| [`docs/CONVENCIONES.md`](docs/CONVENCIONES.md) | Reglas comunes: puertos, errores, configuración, datos semilla, interfaces compartidas |
| [`docs/RUBRICA.md`](docs/RUBRICA.md) | Cómo se calcula la nota (100 puntos) |
| [`docs/ENTREGA.md`](docs/ENTREGA.md) | Cómo entregar (fork + Pull Request), hitos y sustentación |
| [`paquetes/`](paquetes/) | Una ficha por acción: contrato, reglas, requisitos y criterios con puntaje |
| `ruleta/index.html` | Ruleta de asignación (abrir en el navegador; funciona sin conexión) |
| `servicios/` | Aquí van `ms-catalogo`, `ms-inventario`, `ms-pagos`, `ms-pedidos`, `bff-web`, `ms-confiabilidad` |
| `plataforma/` | `descubrimiento/` (A08) y `balanceador/` (A09); `consul/` (A08) |
| `config-repo/` | Configuración por servicio y perfil (A07) |
| `docs/arquitectura/` | C4, UML y ADR (A11) |
| `tests/` | Pruebas transversales (A10) |
| `scripts/` | `verificar_estructura.sh` (reglas automáticas) y los scripts E2E (A12) |

## Regla de oro

Cada servicio es **suyo**: se evalúa el criterio de arquitectura, no la copia del código del docente. En la sustentación cada estudiante debe poder explicar y modificar en vivo lo que entregó.

> Este repositorio es público. Por eso **no contiene soluciones de referencia**, solo los enunciados y los contratos.
