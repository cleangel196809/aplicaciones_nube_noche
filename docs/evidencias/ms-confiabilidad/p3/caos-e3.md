# Registro de experimentos de caos · MercadoAndino

- Fecha: 2026-12-05 07:34:44 -0500 · contexto `kind-andino` · namespace `mercadoandino`
- Carga: Locust (locustio/locust:2.48.0) dentro de la red de kind, usuarios *Comprador* (catálogo, fichas y compra) por el perímetro.
- SLO de la semana 6: p95 ≤ 300 ms y 99,5 % de éxito.

## E1 · Se cae una réplica de ms-pedidos con carga

**Hipótesis.** Si se borra una de las tres réplicas de ms-pedidos con 40 compradores activos, la compra
sigue respondiendo (éxito ≥ 99,5 %), el p95 no pasa de 300 ms y Kubernetes repone el pod en menos de
60 s, sin que nadie intervenga.

**Alcance.** Un pod (`ms-pedidos-55b8cdc5ff-h6kjx`) de los tres de ms-pedidos; 40 usuarios durante 90 s. El resto
del sistema no se toca. Radio de impacto esperado: las peticiones que estaban dentro de ese pod.

**Inyección.** `kubectl delete pod ms-pedidos-55b8cdc5ff-h6kjx --wait=false` a los 31 s de carga.

**Observación.**

| Fase | Peticiones | Fallas | Éxito | p95 más alto (ventana de 10 s) |
|---|---:|---:|---:|---:|
| antes | 586 | 0 | 100.00 % | 43 ms |
| durante la falla (+10 s) | 356 | 0 | 100.00 % | 34 ms |
| después | 838 | 0 | 100.00 % | 49 ms |

- La réplica volvió a estar lista 7 s después del borrado; pods ahora: ms-pedidos-55b8cdc5ff-qbb9x ms-pedidos-55b8cdc5ff-rh48h ms-pedidos-55b8cdc5ff-xr6t9 
- RESTARTS de ms-pedidos: antes 0, después 0 (borrar un pod no es reiniciar: es reemplazar).
- Traza de una compra durante la falla (`9570aa7872a2954c30ae4c5d70212f07`): 11 spans de 5 servicios (bff-web, ms-catalogo, ms-inventario, ms-pagos, ms-pedidos); 0 con error

**Disponibilidad medida frente a la calculada (A06).**

- Medida por Locust en los 93 s del experimento: 1785 peticiones, 0 fallas → **100.0000 %**.
- Una réplica de pedidos estuvo fuera 7 s de 93 s: disponibilidad media por réplica 0.974910.
- ms-confiabilidad (POST /api/v1/escenarios, guardado como `caos-e1-1796474178`) calcula para la cadena
  bff-web → ms-pedidos → (ms-catalogo, ms-inventario) → ms-pagos, tres réplicas cada uno: **99.9984 %** (0.999984205641771).
- Presupuesto de error del SLO 99,5 % (POST /api/v1/presupuesto-error): 216.0000000000002 minutos al mes.
- Lectura: la fórmula supone fallas independientes y conmutación instantánea entre réplicas. La diferencia con
  lo medido son las peticiones que estaban dentro del pod borrado o en conexiones abiertas hacia él: el costo real
  de conmutar, que el modelo no ve.

**Conclusión.** Hipótesis CONFIRMADA en disponibilidad y reposición: el sistema absorbió la pérdida de un tercio
de la capacidad de pedidos y Kubernetes repuso la réplica en 7 s. Revise el p95 de la fase "durante" frente a 300 ms.

## E3 · Se cae una réplica de ms-confiabilidad con carga

**Hipótesis.** Si se borra una de las 3 réplicas de ms-confiabilidad con 30 operadores calculando y
guardando escenarios, el servicio sigue respondiendo (éxito ≥ 99,5 %, p95 ≤ 300 ms), Kubernetes repone la
réplica en menos de 60 s y lo guardado por una réplica se sigue leyendo desde las otras (la base es aparte,
ADR-0013). La disponibilidad medida debe quedar en el orden de la que el propio servicio calcula para sus réplicas.

**Alcance.** Un pod (`ms-confiabilidad-66896f5d59-25rwc`) de 3 (mínimo del HPA: 3); usuarios *Operador* de Locust
(POST /api/v1/disponibilidad/serie, guardar y leer escenarios) durante 90 s. Los demás servicios no se tocan.

**Inyección.** `kubectl delete pod ms-confiabilidad-66896f5d59-25rwc --wait=false` a los 30 s de carga.

**Observación.**

| Fase | Peticiones | Fallas | Éxito | p95 más alto (ventana de 10 s) |
|---|---:|---:|---:|---:|
| antes | 579 | 0 | 100.00 % | 26 ms |
| durante la falla (+10 s) | 334 | 0 | 100.00 % | 25 ms |
| después | 787 | 0 | 100.00 % | 48 ms |

```text
Recorrido                            Peticiones  Fallas  p50 ms  p95 ms  p99 ms  Exito %  p95 frente al SLO
GET /api/v1/escenarios/{id}                 336       0       8      22      59   100.00  cumple
POST /api/v1/disponibilidad/serie          1029       0       7      25     100   100.00  cumple
POST /api/v1/escenarios                     336       0      12      58     150   100.00  cumple
------------------------------------------------------------------------------------------------
Total                                      1701       0       8      33     110   100.00  cumple

Veredicto: p50 8 ms, p95 33 ms y p99 110 ms con 30 usuarios durante 90s (1701 peticiones, 19.0 por segundo): p95 CUMPLE el SLO de 300 ms y el éxito de 100.00 % cumple el 99.5 %
```

- La réplica volvió a estar lista 7 s después del borrado; pods ahora: ms-confiabilidad-66896f5d59-78j4g ms-confiabilidad-66896f5d59-dlr74 ms-confiabilidad-66896f5d59-p4jq8 
- RESTARTS de ms-confiabilidad: antes 0, después 0; HPA con 3 réplicas y CPU al 55 %

**Disponibilidad medida frente a la calculada por el propio servicio.**

- Medida por Locust en los 92 s: 1701 peticiones, 0 fallas → **100.0000 %**.
- Una réplica estuvo fuera 7 s de 92 s: disponibilidad media por réplica 0.974638.
- POST /api/v1/disponibilidad/paralelo con esa disponibilidad, cambiando solo el número de réplicas:

| Réplicas | Calculada por ms-confiabilidad |
|---:|---|
| 1 | 97.4638 % (1-(1-A)^n) |
| 2 | 99.9357 % (1-(1-A)^n) |
| 3 | 99.9984 % (1-(1-A)^n) |
| 6 | 100.0000 % (1-(1-A)^n) |

- Lectura: con una sola réplica, los 7 s de reposición habrían sido caída completa; con 3 en paralelo la
  fórmula promete casi 100 % y la medición lo confirma si no hubo fallas. La fórmula supone fallas independientes
  y conmutación instantánea: lo que no ve son las peticiones que estaban dentro del pod borrado.

**Conclusión.** Hipótesis CONFIRMADA: ms-confiabilidad aguantó la pérdida de una réplica con carga, la repuso en
7 s sin reinicios y los escenarios guardados se siguieron leyendo desde cualquier réplica. Revise el p95 de
la fase "durante" frente a 300 ms.

Informes de Locust: reportes/caos_e1.html, reportes/caos_e2.html, reportes/caos_e3.html y sus CSV con el historial por segundo.
