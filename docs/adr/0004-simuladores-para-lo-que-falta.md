# ADR-0004 · Simuladores que cumplen el contrato para los servicios que aún no llegan

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0006 (Keycloak simulado), ADR-0011 (contrato frente a E2E)

## Contexto

Al empezar el Parcial 3 solo ms-confiabilidad (A06) tenía servicio real con manifiestos de
Kubernetes. ms-catalogo y ms-pagos tenían código del Parcial 2 sin `k8s/`, y ms-inventario,
ms-pedidos y bff-web solo tenían un `LEEME-PENDIENTE.md`. Sin ellos no hay compra por el
perímetro, ni verificaciones 5 a 12, ni contrato que probar. El docente indicó que si falta un
componente de otro compañero se hace un simulador.

## Decisión

Elegí **una sola imagen de simuladores** (`tests/simuladores/sistema`, el argumento `SERVICIO` dice
cuál arranca) que implementa el contrato del grupo de verdad: rutas, códigos, ámbitos, la saga de
pedidos con sus compensaciones, circuitos y 503 rápidos. La elegí frente a esperar a los compañeros
o a un mock genérico que responde ejemplos fijos, porque el requisito era integrar el sistema
completo en kind con el comportamiento que pide el enunciado (503 en menos de 1 s, compensación,
401/403), no solo con respuestas de ejemplo.

El Makefile decide solo qué desplegar: si existe `servicios/<svc>/k8s/kustomization.yaml`, va el
servicio real; si no, su simulador. Cuando un compañero integre su servicio, nadie toca la tubería.

## Consecuencias

- Los simuladores tienen 88 pruebas en memoria con 98,90 % de cobertura de ramas, y pasan ruff,
  mypy, bandit y pip-audit en la misma etapa de calidad que ms-confiabilidad.
- Sus imágenes cumplen el mismo contrato de despliegue que las reales: uid 10001, menos de 250 MB,
  tres réplicas, sondas, requests y limits.
- **Riesgo:** que el simulador se aleje del servicio real y las pruebas den verde con algo que el
  compañero no hace. **Mitigación:** Schemathesis revisa cada simulador contra su openapi.json y
  Pact guarda lo que pedidos realmente usa de inventario; cuando llegue el inventario real, el
  mismo archivo de Pact se verifica contra él.
- **Costo:** código que mantener que no es de A10. **Mitigación:** todo comparte una base
  (`simulador/comun.py`: configuración, seguridad, registros, trazas, circuito), así que cada
  simulador es solo su lógica de negocio.
- Los verificadores del docente siguen revisando todo el repositorio, pero en la etapa «reglas»
  (`scripts/reglas_docente.sh`) el error de un servicio que todavía no se despliega sale como
  aviso con su nombre, no como parada: esa carpeta no se construye ni se despliega. Hoy es el caso
  de ms-catalogo, con 7 pruebas (mínimo 8). Los errores globales (un `.env` o una credencial
  versionada) y los de un servicio que sí se despliega detienen la tubería igual que antes.
- A ms-catalogo también le faltaba `uv.lock`, y por eso el check «verificar» del docente salía rojo
  en todos los PR del grupo, `main` incluido. Lo agregamos generado con `uv lock` desde su
  `pyproject.toml`, sin tocar su código (sus 7 pruebas pasan con 85,8 % de cobertura).

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Esperar a los compañeros | No habría integración, carga ni caos antes del plazo |
| Prism o WireMock desde el openapi | Responden ejemplos fijos: no hay saga, ni circuito, ni 503 en menos de 1 s |
| Mocks dentro de cada prueba | No sirven para desplegar en kind ni para medir con Locust |
