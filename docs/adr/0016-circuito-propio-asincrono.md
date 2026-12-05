# ADR-0016 · Circuito propio hacia la base en vez de pybreaker

- **Estado:** aceptada · **Fecha:** 2026-12-03 · **Autor:** Carlos Andrés Wilches Guerra (A06)
- **Relacionadas:** ADR-0013 (base propia)

## Contexto

ms-confiabilidad no llama a otros servicios, pero depende de su base. Si la base cae, cada petición
esperaría el timeout de conexión (2 s) y las réplicas se llenarían de peticiones colgadas. La primera
idea fue `pybreaker`, la librería que usamos en el Parcial 2.

## Decisión

Elegí **un circuito propio** (`app/resiliencia.py`: cerrado → abierto → medio abierto, con reloj
inyectable) frente a `pybreaker`, porque el requisito era fallar rápido SIN poner en fila las
consultas sanas. Al leer el código de pybreaker vi que `CircuitBreaker.call` hace
`with self._lock: return self.state.call(...)`: guarda el candado mientras corre la consulta, así
que todas las consultas del pod pasan una por una. El circuito propio usa el candado solo para
cambiar de estado (microsegundos) y la consulta corre fuera de él.

## Consecuencias

- Con la base caída, después de los fallos configurados el servicio responde **503 con
  `Retry-After` en milisegundos**, y deja pasar una sola prueba en medio abierto para volver.
- Las pruebas usan un reloj falso: el paso a medio abierto se prueba sin dormir (`tests/test_circuito.py`).
- **Costo:** es código nuestro que mantener (unas 150 líneas con comentarios). **Mitigación:**
  `tests/test_circuito.py` cubre la apertura, el medio abierto con una sola llamada a la vez, los
  errores de negocio que no lo abren y el 503 rápido con la base caída.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| `pybreaker` | Su candado serializa las consultas: con la base lenta, el pod entero espera en fila |
| `aiobreaker` / `purgatory` | Proyectos poco mantenidos; otra dependencia para algo pequeño |
| Sin circuito (solo timeout) | Cada petición paga 2 s mientras la base no vuelva |
