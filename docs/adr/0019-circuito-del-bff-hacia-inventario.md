# ADR-0019 · Circuito en el BFF hacia ms-inventario (lo pidió el experimento de caos E2)

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0008 (sondas), ADR-0016 (circuito propio de ms-confiabilidad)

## Contexto

En el primer experimento E2 (ms-inventario en 0 réplicas con 30 compradores), la compra ya fallaba
bien: ms-pedidos tiene circuito y respondía 503 en 12 ms. Pero el BFF no tenía circuito hacia
inventario: cada ficha de producto esperaba el timeout de conexión del grupo (2 s, CONVENCIONES §8)
antes de responder 503 (*503 en 2,009 s*), y cuando inventario volvió, la fase «después» todavía
tenía p95 de 2000 ms y 98,69 % de éxito. El BFF quemaba sus conexiones esperando a un servicio que
no estaba.

## Decisión

Elegí **poner en el BFF el mismo circuito que ya usa ms-pedidos** (`Circuito` de
`simulador/comun.py`: se abre con 5 fallos seguidos y prueba de nuevo a los 10 s, configurable con
`BFF_BREAKER_FALLOS` y `BFF_BREAKER_RESET_SEGUNDOS`) frente a solo bajar el timeout, porque el
requisito era que una dependencia caída no le cueste 2 s a cada petición del canal, y bajar el
timeout seguiría pagando el tiempo de espera en todas.

El catálogo usa el mismo circuito: con él abierto responde degradado (`disponible: null`,
`degradado: true`) en vez de fallar. La ficha, que sí necesita el número exacto, responde 503 al
instante y nombra al culpable. `/diagnostico` muestra el estado del circuito de cada réplica.

## Consecuencias

Medido con el mismo experimento antes y después (`reportes/caos.md`):

| E2 | Sin circuito en el BFF | Con circuito | Ensayo desde cero, mismo código |
|---|---|---|---|
| Ficha con inventario caído | 503 en 2,009 s | 503 en 0,006 s (`"circuito": "abierto"`) | 503 en 0,005 s |
| Fase «después»: éxito y p95 | 98,69 % · 2000 ms | 99,51 % · 49 ms | 97,77 % · 37 ms |

- El éxito de la fase «después» cambia de una corrida a otra (99,51 % y 97,77 %): esa fase arranca
  cuando inventario vuelve, y los circuitos siguen abiertos hasta su prueba de los 10 s. En el
  ensayo todas las fallas de E2 fueron 503 (`reportes/caos_e2_failures.csv`): ninguna espera larga
  ni ningún 500. Lo que el circuito cambió en todas las corridas es el p95 de esa fase: de 2000 ms
  a menos de 50 ms ([evidencia](../evidencias/p3/caos.md)).
- La prueba `test_con_inventario_caido_el_circuito_del_bff_se_abre_y_responde_sin_esperar` lo fija
  con reloj falso (sin dormir).
- **Costo:** durante los primeros segundos de la caída, cada réplica del BFF todavía paga el
  timeout de 2 s hasta juntar los 5 fallos: la peor ventana de 10 s de la fase «durante» sigue con
  p95 de 2000 ms (la mediana es de 7 ms). **Mitigación:** son las primeras peticiones de cada
  réplica, no todas; bajar el timeout de conexión a 0,5 s dentro del clúster lo reduciría, pero es
  un acuerdo del grupo (CONVENCIONES §8) y queda propuesto como deuda en `docs/PRODUCCION.md`.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Solo bajar el timeout del BFF | Cada petición seguiría esperando, aunque menos, mientras inventario no esté |
| Reintentar en el BFF | Con la dependencia caída, reintentar multiplica la carga y la espera |
| Sacar al BFF de «listo» si inventario cae | Cascada: el catálogo, que puede responder degradado, también desaparecería (ADR-0008) |
