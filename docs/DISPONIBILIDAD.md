# Disponibilidad de la plataforma MercadoAndino

Autor: Carlos Andrés Wilches Guerra · Acción A06

Todos los números se obtuvieron con `ms-confiabilidad` (puerto 8005). `minutos_mes` = 43 200 (30 días). Debajo de cada tabla está la petición que la reproduce.

## 1. Cadena de compra (en serie)

Una compra pasa por los cinco servicios: si **cualquiera** cae, la compra falla. Por eso la disponibilidad se multiplica.

| Servicio de la cadena | A individual | Fuente del dato | Supuesto o medición |
|---|---|---|---|
| `bff-web` | 0,999 | SLA típico de un servicio propio en la nube | Supuesto |
| `ms-pedidos` | 0,999 | SLA típico de un servicio propio en la nube | Supuesto |
| `ms-catalogo` | 0,9995 | Solo lectura: menos fuentes de falla | Supuesto |
| `ms-inventario` | 0,999 | SLA típico de un servicio propio en la nube | Supuesto |
| `ms-pagos` | 0,998 | Depende de una pasarela externa que no controlamos | Supuesto |
| **Compuesta (producto)** | **0,994511 (99,4511 %)** | `prod(Ai)` = 0,999 × 0,999 × 0,9995 × 0,999 × 0,998 | Calculado |
| **Minutos/mes de indisponibilidad** | **237,10 min** (≈ 4 h) | `(1 - 0,994511) × 43 200` | Calculado |

```bash
curl -X POST http://localhost:8005/api/v1/disponibilidad/serie -H "Content-Type: application/json" \
  -d '{"servicios":[{"nombre":"bff-web","disponibilidad":0.999},{"nombre":"ms-pedidos","disponibilidad":0.999},{"nombre":"ms-catalogo","disponibilidad":0.9995},{"nombre":"ms-inventario","disponibilidad":0.999},{"nombre":"ms-pagos","disponibilidad":0.998}]}'
```

**Conclusión:** ningún servicio baja del 99,8 %, pero la cadena queda en **99,45 %**. Cada eslabón suma su indisponibilidad.

## 2. (a) Dos réplicas de `ms-pagos`

`ms-pagos` es el eslabón más débil. Con dos réplicas independientes basta con que **una** responda:

| Cálculo | Fórmula | Resultado |
|---|---|---|
| `ms-pagos` con 2 réplicas | `1-(1-A)^n` = 1 − (1 − 0,998)² = 1 − 0,000004 | **0,999996** (0,17 min/mes) |
| Cadena con `ms-pagos` replicado | `prod(Ai)` = 0,999 × 0,999 × 0,9995 × 0,999 × 0,999996 | **0,996501 (99,6501 %)** |
| Minutos/mes de la cadena | `(1 - 0,996501) × 43 200` | **151,18 min** (antes 237,10) |

```bash
curl -X POST http://localhost:8005/api/v1/disponibilidad/paralelo -H "Content-Type: application/json" \
  -d '{"disponibilidad":0.998,"replicas":2}'
```

## 3. (b) ¿Qué mejora más: agregar réplicas o reducir el MTTR a la mitad?

Supuesto para `ms-pagos`: MTBF = 720 h (una falla al mes) y MTTR = 1,44 h, lo que da A = 0,998, coherente con la tabla.

| Opción | Fórmula | A de `ms-pagos` | Cadena | Min/mes de la cadena |
|---|---|---|---|---|
| Situación actual | `MTBF/(MTBF+MTTR)` = 720 / 721,44 | 0,998004 | 0,994511 | 237,10 |
| MTTR a la mitad (0,72 h) | `MTBF/(MTBF+MTTR)` = 720 / 720,72 | 0,999001 | 0,995509 | 194,01 |
| Dos réplicas | `1-(1-A)^n` | 0,999996 | 0,996501 | **151,18** |

```bash
curl "http://localhost:8005/api/v1/disponibilidad/mttr?mtbf_horas=720&mttr_horas=0.72"
```

**Argumento:**
1. **Las réplicas mejoran más**, porque convierten la indisponibilidad de `ms-pagos` de 0,2 % en 0,0004 % (la elevan al cuadrado). Reducir el MTTR a la mitad solo la divide entre 2.
2. **Pero las réplicas solo valen si las fallas son independientes.** Si ambas réplicas comparten la misma base de datos, la misma zona o la misma pasarela caída, fallan juntas y `1-(1-A)^n` deja de ser válida. Reducir el MTTR (alertas, despliegue automático, *runbooks*) mejora **todas** las fallas, incluidas las correlacionadas. La recomendación es replicar `ms-pagos` en zonas distintas **y** trabajar el MTTR.

## 4. (c) MTBF efectivo de la cadena

Con MTBF individual de 2 000 h por servicio y 5 servicios en serie:

| Fórmula | Resultado |
|---|---|
| `MTBF/n` = 2 000 / 5 | **400 h ≈ 16,67 días** |

```bash
curl -X POST http://localhost:8005/api/v1/mtbf/serie -H "Content-Type: application/json" \
  -d '{"mtbf_individual_horas":2000,"servicios":5}'
```

En serie, cualquier falla tumba la cadena, así que las fallas se suman: cinco servicios fallan cinco veces más seguido que uno. Supone fallas independientes y una tasa de falla constante.

## 5. (d) Presupuesto de error para el SLO propuesto

**SLO propuesto para la cadena de compra: 99,5 %.**

| Fórmula | Fracción | Minutos/mes |
|---|---|---|
| `1-SLO` = 1 − 0,995 | 0,005 | **216 min** (3 h 36 min) |

```bash
curl -X POST http://localhost:8005/api/v1/presupuesto-error -H "Content-Type: application/json" \
  -d '{"slo":0.995}'
```

**Justificación:**
- Con la arquitectura actual (237,10 min de caída al mes) **no se cumple** este SLO: se gasta más que los 216 minutos permitidos.
- Con dos réplicas de `ms-pagos` (151,18 min) **sí se cumple**, y sobran unos 65 minutos de presupuesto para despliegues y experimentos.
- Por eso el SLO de 99,5 % sirve de **argumento para financiar la réplica** de `ms-pagos`. No propongo 99,9 % (43,2 min): exigiría replicar toda la cadena.
---

# Versión 2 (Parcial 2)

## 6. Escenarios guardados (CRUD con persistencia)

Desde el Parcial 2 la calculadora guarda escenarios en `ms-confiabilidad`. Cada servicio aporta `A efectiva = 1 − (1 − A)^réplicas` y la cadena es el producto. Los números de este documento se reproducen así (con un token con `confiabilidad:escribir`):

```bash
# La cadena de compra de la sección 1 como escenario guardado (hay que mandar el token)
curl -X POST http://localhost:8005/api/v1/escenarios -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"nombre":"cadena-compra","slo":0.995,"servicios":[{"nombre":"bff-web","disponibilidad":0.999},{"nombre":"ms-pedidos","disponibilidad":0.999},{"nombre":"ms-catalogo","disponibilidad":0.9995},{"nombre":"ms-inventario","disponibilidad":0.999},{"nombre":"ms-pagos","disponibilidad":0.998}]}'
# → indisponibilidad_minutos_mes ≈ 237,10 y cumple_slo = false

# La opción (a) de la sección 2: dos réplicas de pagos, sin volver a escribir el escenario
curl -X PATCH http://localhost:8005/api/v1/escenarios/1 -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"replicas":{"ms-pagos":2}}'
# → indisponibilidad_minutos_mes ≈ 151,18 y cumple_slo = true
```

El servicio recalcula el resultado cada vez que lee el escenario, así que si cambia una fórmula o un `minutos_mes` por defecto, los escenarios viejos se actualizan solos. Vector de control (se verifica en las pruebas): cinco servicios al 99,9 % dan ≈ 215,57 min/mes, y con dos réplicas de pagos ≈ 172,58 min/mes.

## 7. SLO de los seis servicios

Propuesta para `docs/SLO.md` (A11). Todos son a 30 días; presupuesto = (1 − SLO) × 43 200. Cada servicio de la cadena de compra lleva un SLO **más alto** que el de la cadena (99,5 %), porque en serie las indisponibilidades se suman.

| Servicio | SLI de disponibilidad (peticiones sin 5xx) | SLO | Presupuesto (min) | SLI de latencia |
|---|---|---|---|---|
| `bff-web` | sin 5xx / total | 99,9 % | 43,2 | p95 < 500 ms |
| `ms-pedidos` | sin 5xx / total | 99,9 % | 43,2 | p95 < 500 ms |
| `ms-catalogo` | sin 5xx / total | 99,95 % | 21,6 | p95 lecturas < 300 ms |
| `ms-inventario` | sin 5xx / total | 99,9 % | 43,2 | p95 < 300 ms |
| `ms-pagos` | sin 5xx / total | 99,8 % | 86,4 | p95 < 800 ms (pasarela externa) |
| `ms-confiabilidad` | sin 5xx / total | 99,5 % | **216** | p95 lecturas < 300 ms |

Si A11 cambia un valor en `docs/SLO.md`, se actualiza esta tabla (manda `docs/SLO.md`).

# Versión 3 (Parcial 3)

## 8. Lo que predice el servicio frente a lo que se midió en el clúster

En el Parcial 3 ms-confiabilidad corre en kind con tres réplicas, y lo usé para revisar sus propias
cuentas: en los experimentos de caos se rompe algo con carga, Locust mide y el servicio calcula con
lo que se midió. Corrida del ensayo desde cero del 5 de diciembre de 2026
([caos-e3.md](evidencias/ms-confiabilidad/p3/caos-e3.md)):

| Experimento | Qué se rompió | Medido por Locust | Calculado por ms-confiabilidad |
|---|---|---|---|
| E1 | 1 de las 3 réplicas de ms-pedidos, 40 compradores, 93 s | 1785 peticiones, 0 fallas → 100 % | cadena de compra con 3 réplicas por servicio: 99,9984 % |
| E3 | 1 de las 3 réplicas de ms-confiabilidad, 30 operadores, 92 s | 1701 peticiones, 0 fallas → 100 % | 3 réplicas con A = 0,974638: 99,9984 % |

**De dónde sale la A de cada réplica.** El pod borrado estuvo fuera 7 s. Repartido entre las tres
réplicas durante los 92 s del experimento: A = 1 − 7 / (3 × 92) = **0,974638**. Con esa A y
`POST /api/v1/disponibilidad/paralelo`, cambiando solo el número de réplicas:

| Réplicas | Disponibilidad calculada | Minutos al mes fuera | Fallas esperadas en 1701 peticiones |
|---:|---:|---:|---:|
| 1 | 97,4638 % | 1095,65 | 43,1 |
| 2 | 99,9357 % | 27,79 | 1,1 |
| 3 | 99,9984 % | 0,70 | 0,03 |
| 4 | 99,99996 % | 0,02 | ≈ 0 |
| 6 | ≈ 100 % | ≈ 0 | ≈ 0 |

**Lectura.** Con tres réplicas la fórmula esperaba 0,03 fallas y Locust midió 0, así que las dos
cifras concuerdan. Con una sola réplica, esos 7 s habrían sido 43 peticiones perdidas. El presupuesto
del SLO de 99,5 % es de 216 min al mes: una réplica lo gastaría cinco veces, dos ya cumplen y tres
dejan casi todo el presupuesto libre.

**Lo que la fórmula no ve.** `1 − (1 − A)^n` supone que las réplicas fallan **por separado**. En kind
las tres réplicas comparten un nodo y una base (StatefulSet de una réplica), así que si cae el nodo
o la base caen todas a la vez. Por eso subir a 6 réplicas no protege contra esas fallas, y en kind
el presupuesto lo gastan el nodo, la base y los despliegues, no la pérdida de un pod. Lo que sí
cambiaría el número real: un segundo nodo con `topologySpreadConstraints` y una réplica de la base
(deudas D11 y D6 de `docs/PRODUCCION.md`). Las réplicas que suma el HPA, de 3 a 6, son para la
latencia, no para la disponibilidad.
