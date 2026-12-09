# ADR-009 · Kubernetes en kind con manifiestos planos por servicio

- **Estado:** aceptada
- **Fecha:** 2026-12-06
- **Autor:** Andrés Camilo Cortés Vela (A11)
- **Relacionada con:** ADR-002 (descubrimiento con Consul), ADR-012 (actualización progresiva)

## Contexto

Operaciones de MercadoAndino ya no acepta un documento de instalación: exige un artefacto reproducible que corra en **tres réplicas**, reemplace sola una réplica que muera y se actualice sin cortar el tráfico. Docker Compose (Parcial 2) arranca el sistema, pero no reemplaza réplicas, no hace actualizaciones progresivas ni saca un contenedor del balanceo cuando no está listo. El clúster de evaluación es **kind** con Kubernetes 1.36; la nube pública está fuera de alcance.

## Alternativas consideradas

1. **Seguir con Docker Compose** (`deploy.replicas`, `restart: always`).
   - A favor: ya existe, un solo archivo.
   - En contra: sin sondas de readiness que saquen tráfico, sin `RollingUpdate` ni `rollout undo`, sin `Service` con DNS estable por réplica.
2. **Helm** con un chart por servicio.
   - A favor: plantillas y valores por entorno; un comando instala todo.
   - En contra: una capa más de abstracción para seis servicios pequeños; el equipo tendría que aprender Go templates en una semana.
3. **Manifiestos planos en `servicios/<svc>/k8s/`** aplicados con `kubectl apply`, con `kustomize` (A07) solo para los overlays de entorno.
   - A favor: cada dueño ve y explica cada línea; `kubectl apply -k` es nativo; nada que instalar.
   - En contra: algo de YAML repetido entre servicios.

## Decisión

Alternativa 3. Cada servicio versiona su `Deployment`, `Service`, `ConfigMap`, plantilla de `Secret` y, si aplica, su base de datos en `servicios/<svc>/k8s/`. Un `Makefile` por servicio expone `imagen`, `cluster`, `desplegar` y `probar`. Un solo namespace: `mercadoandino`. El `Service` + DNS interno reemplaza al registro de Consul para la resolución entre servicios (A08 decide qué queda de Consul, ADR-002 se mantiene para Compose).

## Consecuencias

**Positivas**
- `kubectl get deploy` muestra `READY 3/3`; un pod borrado se reprograma solo; `rollout undo` vuelve a la versión anterior.
- El mismo `Makefile` funciona en el portátil y en GitHub Actions.

**Negativas**
- YAML parecido en seis carpetas: se acepta por legibilidad; A07 puede extraer la base común con kustomize.
- kind no es producción: sin balanceador externo real ni almacenamiento replicado.

## Evidencia en el repositorio

- `servicios/ms-pagos/k8s/` y `servicios/ms-pagos/Makefile`.
- Flujo `.github/workflows/ms-pagos.yml`, job «Despliegue en kind y evidencias» (`kubectl get deploy,pods,svc`, `rollout status`, `rollout undo`).
