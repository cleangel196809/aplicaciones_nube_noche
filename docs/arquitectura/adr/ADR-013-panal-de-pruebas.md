# ADR-013 · Panal de pruebas: contrato e integración antes que extremo a extremo

- **Estado:** aceptada
- **Fecha:** 2026-12-06
- **Autor:** Andrés Camilo Cortés Vela (A11)
- **Relacionada con:** ADR-003 (comunicación REST), ficha A10

## Contexto

La pregunta detonadora de la semana 9: una tubería despliega en once minutos un cambio de una línea que deja a ms-pedidos devolviendo 500 durante cuarenta minutos. Le faltaban **pruebas de contrato**. Con seis servicios, probar todo extremo a extremo es lento e intermitente; probar solo unidades no detecta que un productor cambió un campo.

## Alternativas consideradas

1. **Pirámide clásica** (muchas unitarias, pocas de integración, algunas E2E).
   - En contra: en microservicios el riesgo está en las fronteras (HTTP, base, otro servicio), justo donde las unitarias no miran.
2. **Muchas E2E** (un recorrido por cada caso).
   - En contra: lentas, frágiles, exigen el sistema entero arriba; un fallo no dice qué servicio rompió el contrato.
3. **Panal**: ~50 % integración y componente, ~30 % unitarias, ~15 % contrato, ≤ 5 % E2E.

## Decisión

Alternativa 3:

- **Integración/componente:** la aplicación real con `httpx.AsyncClient` + `ASGITransport` (sin abrir puerto) y la red simulada con `MockTransport`. Nunca se simulan a la vez el repositorio y el cliente HTTP.
- **Unitarias:** la capa de servicio con dobles en memoria.
- **Contrato:** Schemathesis sobre el `openapi.json` de cada servicio, en cada PR; Pact entre pedidos e inventario (A10).
- **E2E:** tres o cuatro recorridos críticos (compra, cancelación, autenticación) en `scripts/e2e-k8s.sh`, nocturnos (A12).
- **Deterministas:** `pytest -p no:randomly` y `-p randomly` deben coincidir; Schemathesis con `derandomize=True`.
- **Cobertura de ramas** ≥ 80 % (`--cov-branch`), no de líneas.

## Consecuencias

**Positivas**
- En ms-pagos, Schemathesis encontró tres defectos que ninguna prueba escrita a mano había visto (un 500 con un SKU con caracteres de control, parámetros desconocidos ignorados y un `limite` sin máximo en el contrato).
- Las pruebas de cada servicio corren en segundos y en cada push.

**Negativas**
- Los contratos deben mantenerse: un cambio de esquema obliga a actualizar el OpenAPI (es justamente la intención).

## Evidencia en el repositorio

`servicios/ms-pagos/tests/test_p3_contrato_schemathesis.py`, `test_p3_integracion_async.py`, `test_servicio.py`; job «Calidad y pruebas» de `.github/workflows/ms-pagos.yml` (cobertura de ramas 98 %).
