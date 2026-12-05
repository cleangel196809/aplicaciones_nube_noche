# ADR-0012 · Tubería por etapas con puertas, y ninguna prueba intermitente se deja en verde

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0010 (SHA), ADR-0011 (contrato frente a E2E). Diagrama en
  [`docs/TUBERIA.md`](../TUBERIA.md).

## Contexto

La tubería del Parcial 2 corría ruff y pytest con 70 % de cobertura de LÍNEAS y construía la
imagen sin escanearla. El Parcial 3 pide ruff, mypy, bandit, pip-audit, trivy (crítica y alta) y
cobertura de RAMAS ≥ 80 % por servicio, donde cualquier hallazgo detiene el flujo, y prohíbe dejar
pruebas intermitentes en verde.

## Decisión

Elegí **cuatro etapas encadenadas con `needs`, donde una puerta en rojo impide que empiece la
siguiente** (reglas, calidad y contrato en paralelo → imágenes → kind) frente a un solo trabajo
largo o a puertas que solo avisan, porque el requisito era que nada llegue a construirse ni a
desplegarse con un hallazgo abierto, y que el que rompe algo lo sepa en minutos.

Política de pruebas intermitentes:

1. Toda suite corre DOS veces: `-p no:randomly` (orden fijo, con la cobertura) y `-p randomly`
   (orden aleatorio). Si dan distinto, una prueba depende de otra y se corrige.
2. Se elimina la causa: reloj inyectado (circuitos, muestreo, tokens), semilla fija
   (Hypothesis con `derandomize=True`), datos aislados (un sistema en memoria nuevo por prueba,
   SKU únicos) y nada de `sleep` para esperar: se espera una condición con tiempo límite.
3. Si no se puede arreglar el mismo día, se BORRA y se abre un issue con el riesgo que queda sin
   cubrir. Nunca se le pone `@flaky(reruns=3)` ni se reintenta el trabajo hasta que salga verde:
   una prueba que a veces falla enseña a ignorar el rojo.

## Consecuencias

- Del push al veredicto de calidad y contrato pasan unos minutos; las imágenes solo se construyen
  si las tres puertas pasaron, y kind solo arranca con imágenes ya escaneadas.
- `fail-fast: false` dentro de cada matriz: si fallan dos servicios se ven los dos errores, pero
  la etapa siguiente no empieza.
- `concurrency` cancela la corrida vieja de la misma rama: nadie mira resultados de código viejo.
- **Costo:** una prueba intermitente bloquea a todo el grupo hasta que se arregla o se borra.
  **Mitigación:** las causas típicas ya están eliminadas por diseño (reloj, semilla y datos); en la
  semana del Parcial 3, la suite pasó igual en ambos órdenes en todas las corridas.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Puertas que solo avisan (`continue-on-error`) | Los avisos se ignoran; el enunciado pide que cualquier hallazgo detenga |
| Reintentar pruebas que fallan (`pytest-rerunfailures`) | Esconde la intermitencia; está prohibido dejarlas en verde |
| Un solo trabajo con todo en serie | Más lento y el primer error tapa los demás |
| Cobertura de líneas | Una condición `if` con una sola rama probada cuenta como cubierta; la rúbrica pide ramas |
