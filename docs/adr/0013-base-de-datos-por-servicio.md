# ADR-0013 · Base de datos propia de ms-confiabilidad (PostgreSQL en un StatefulSet)

- **Estado:** aceptada · **Fecha:** 2026-12-03 · **Autor:** Carlos Andrés Wilches Guerra (A06)
- **Relacionadas:** ADR-0014 (HPA), ADR-0016 (circuito hacia la base)

## Contexto

En el Parcial 2 los escenarios se guardaban en SQLite dentro del contenedor. Con tres réplicas en
Kubernetes eso rompe el criterio F2 («cálculos persistentes y réplicas sin estado propio»): cada pod
tendría su propia copia y un `GET` podía no encontrar lo que otra réplica acababa de crear. Además, un
pod reemplazado perdía todo.

## Decisión

Elegí **una base PostgreSQL propia del servicio** (StatefulSet `confiabilidad-bd`, 1 réplica, volumen
de 1 Gi) frente a una base compartida del grupo, porque el requisito era que las tres réplicas fueran
intercambiables sin acoplar a ms-confiabilidad con el esquema de otro equipo (base de datos por
servicio). Una NetworkPolicy deja que solo los pods `app: ms-confiabilidad` lleguen al puerto 5432.
La contraseña la genera `scripts/crear_secretos.sh` al desplegar.

## Consecuencias

- Las réplicas no guardan nada propio: en la carga de Locust, `GET /api/v1/escenarios/{id}` encontró
  siempre lo que otra réplica acababa de guardar (872 lecturas, 0 fallas).
- **Costo:** la base es una sola réplica: si cae, los escenarios no se pueden leer ni guardar.
  **Mitigación:** la readiness mira la base (los pods salen del Service y no reciben tráfico que no
  pueden atender), la liveness NO la mira (no hay reinicios en cascada; verificación 11) y un circuito
  responde 503 en milisegundos mientras la base no vuelva (ADR-0016). Los cálculos puros
  (`/disponibilidad`, `/presupuesto-error`, `/latencia`) no tocan la base y siguen respondiendo.
- Alta disponibilidad de la base (réplica en espera, copias) queda como deuda en la lista de producción.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| SQLite en cada pod | Estado por réplica: lecturas inconsistentes y datos perdidos al reemplazar un pod |
| Base compartida del grupo | Acopla esquemas y despliegues entre equipos; una migración ajena puede romper este servicio |
| Solo memoria | Se pierde todo en cada despliegue: no cumple «cálculos persistentes» |
