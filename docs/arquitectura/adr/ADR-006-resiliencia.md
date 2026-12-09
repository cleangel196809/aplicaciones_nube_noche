# ADR-006 · Resiliencia: reintento con jitter, cortocircuito por dependencia y mamparo

- **Estado:** aceptada (reemplaza el «trabajo futuro» de ADR-003)
- **Fecha:** 2026-11-28
- **Autor:** Andrés Camilo Cortés Vela (A11)

## Contexto

ADR-003 eligió comunicación síncrona (REST con `httpx`). Su costo es el **acoplamiento temporal**: si ms-inventario cae o se pone lento, la compra entera se cae o se pone lenta, y los llamadores se quedan esperando con conexiones ocupadas (falla en cascada). El presupuesto de timeouts del Parcial 1 (8 s BFF → pedidos, 3 s hacia cada dependencia, respuesta < 4 s con la dependencia caída) sigue vigente.

## Alternativas consideradas

1. **Solo timeouts** (lo del Parcial 1).
   - A favor: simple.
   - En contra: un fallo transitorio de 50 ms se convierte en un error para el cliente; con la dependencia caída, **cada** petición paga el timeout completo y sigue golpeando a un servicio que intenta recuperarse.
2. **Reintentos sin más.**
   - A favor: absorbe fallos transitorios.
   - En contra: sin tope ni espera aleatoria multiplica la carga justo cuando la dependencia está débil (tormenta de reintentos); reintentar un `POST` sin `Idempotency-Key` puede duplicar efectos.
3. **Una malla de servicios (Istio/Linkerd) que haga reintentos y cortocircuito fuera del código.**
   - A favor: política uniforme y sin código.
   - En contra: requiere Kubernetes (semana 8); fuera del alcance del parcial; oculta el mecanismo que el curso quiere enseñar.
4. **Reintento acotado con jitter + cortocircuito por dependencia + mamparo, en el código** (tenacity + pybreaker + semáforo).
   - A favor: cada mecanismo cubre un fallo distinto; se prueba con pytest; se configura por servicio.
   - En contra: lógica repetida en cada servicio Python; hay que elegir bien qué cuenta como fallo.

## Decisión

Alternativa 4, con estas reglas (`CONVENCIONES-P2 §5`):

| Mecanismo | Regla | Configuración |
|---|---|---|
| Reintento | Solo operaciones seguras (`GET`, `PUT`/`DELETE` idempotentes, `POST` con `Idempotency-Key`) y solo ante errores de red o lectura agotada; **nunca** ante 4xx. Espera exponencial + jitter, todo dentro de un presupuesto menor que el timeout del llamador | `<PFX>_REINTENTOS_MAX` (1–5, defecto 3) |
| Cortocircuito | **Uno por dependencia.** Abre tras N fallos (red, timeout, 5xx; nunca 4xx); con el circuito abierto responde 503 con `Retry-After` en < 1 s **sin tocar la red**; semiabierto tras el reset | `<PFX>_BREAKER_FALLOS` (5), `<PFX>_BREAKER_RESET_SEGUNDOS` (30) |
| Mamparo | Semáforo en las escrituras: si está lleno, 503 + `Retry-After` en vez de encolar | `<PFX>_MAMPARO_MAX_CONCURRENTES` (20) |
| Readiness | `/health/ready` toca la base; Consul registra esa comprobación y deja de enviar tráfico a una réplica sin base | — |

Si se agota el presupuesto, el código de respuesta depende de la **causa** del último intento: sin conexión → 503 «no disponible»; conectó pero no respondió → 504 «no respondio».

## Consecuencias

**Positivas**
- Un fallo transitorio de red no llega al cliente.
- Con inventario caído, ms-pagos responde en 0,78–0,91 s con el circuito cerrado y en **0,004 s** con el circuito abierto (medido).
- Un SKU inexistente (404) no abre el circuito; un circuito abierto de inventario no afecta a una compra con `reserva_id` (solo catálogo).

**Negativas**
- Mientras el circuito está abierto se rechazan también peticiones que habrían funcionado (falsos negativos durante `RESET_SEGUNDOS`).
- El estado del circuito es **por proceso**: con dos réplicas de ms-pagos, cada una abre el suyo.
- Los reintentos alargan la latencia del peor caso (dentro del presupuesto).

**Trabajo futuro:** circuito compartido o métricas del estado del circuito en Grafana; colas para absorber picos (semana 6).

## Evidencia en el repositorio

- `servicios/ms-pagos/app/resiliencia.py` · `app/clientes/base.py` · `app/registro_consul.py`.
- `servicios/ms-pagos/tests/test_resiliencia_p2.py` (reintento recupera, 4xx no se reintenta, 5xx abre el circuito, 503 en < 1 s sin red, circuito por dependencia, cierre tras reset, 404 no abre, mamparo, 503/504 según la causa).
- `docs/arquitectura/uml/UML-secuencia-circuito.md`.
