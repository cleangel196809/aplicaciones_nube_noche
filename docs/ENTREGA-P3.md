# MercadoAndino v3 · Paquete P4

Juan Camilo Malpica Silva · A01 Catálogo y A12 Integración, observabilidad y E2E.

El microservicio se basa en el catálogo del Parcial 2, commit `7cd4c56`. El enunciado del Parcial 3 pide un Pull Request por acción a `main`, sus hashes y un PDF de evidencias de hasta 20 páginas.

La rama de A12 parte de `main` oficial. Para ejecutar sus verificaciones, usa un checkout que contenga también la rama A01, que aporta `scripts/p3-kind.ps1`, `scripts/p3-smoke.ps1` y los manifiestos del catálogo.

## A01 · ms-catalogo

Desde la raíz, con Docker, kind, kubectl y PowerShell 7 disponibles:

```powershell
pwsh -NoProfile -File scripts/p3-kind.ps1
pwsh -NoProfile -File scripts/p3-smoke.ps1 -ProbarRecuperacion -ProbarBase -ProbarRollout
```

Los comandos apuntan al contexto `kind-andino` y al namespace `mercadoandino`. La URL interna del catálogo es `http://ms-catalogo:80`. Para el escenario de carga del Service completo, ejecuta Locust desde un cliente dentro del clúster o por el perímetro del grupo. Un port-forward directo al Service termina en un solo pod y permite medir una réplica.

```powershell
cd servicios/ms-catalogo
uv sync --locked
uv run --locked pytest -q -p no:randomly --cov=app --cov-branch --cov-fail-under=80
uv run --locked pytest -q -p randomly --randomly-seed=312
uv run --locked locust -f locustfile.py --headless -u 35 -r 7 -t 45s --host http://127.0.0.1:8001 --csv locust-a01
```

El escenario de Locust consulta el listado filtrado y el detalle del SKU de ejemplo. El percentil p95 se compara con el umbral de 300 ms; el porcentaje de éxito es el observado durante la muestra. El SLO mensual de disponibilidad es 99,5 % en 30 días. El informe de carga debe incluir usuarios, tasa de arranque, duración, solicitudes, fallos y p50/p95/p99.

`P3_TEST_POSTGRES_URL` activa la prueba adicional contra una base PostgreSQL dedicada. Su valor va en el entorno de ejecución. Usa una base desechable y distinta de producción.

## A12 · Integración

Consulta [docs/E2E.md](E2E.md) para arrancar Compose y la pila de observabilidad, y para repetir las verificaciones de kind. El flujo nocturno queda en `.github/workflows/p3-a12-nocturno.yml`. Para activar el modo completo en GitHub Actions, configura `P3_GRUPO_KUSTOMIZE` con la ruta de los manifiestos del grupo y `P3_PASS_CLIENTE` como secreto de la cuenta de pruebas. El modo completo falla si faltan componentes o evidencia requerida.

El alcance del checkout incluye el catálogo y el aporte de observabilidad. Las pruebas de compra, cancelación, pérdida de inventario y traza de tres servicios dependen de los manifiestos e imágenes reales de pedidos, inventario, pagos, BFF, confiabilidad, Keycloak y Traefik del grupo.

## Evidencia de laboratorio y defensa

Al repetir en kind, conserva los resultados de tamaño de imagen, UID, tres pods, rollout y reversión, caída de base, recuperación y carga. Adjunta las ejecuciones de CI y los enlaces de ambos PR al PDF de evidencias.

En la sustentación de 12 minutos, dedica unos tres minutos a imagen y arquitectura, tres a sondas y rollout, dos a pruebas y SLO y cuatro al cambio en vivo y preguntas. Practica cambiar el límite del mamparo o retirar una réplica con tráfico activo. Explica el efecto observado con los resultados de la corrida.
