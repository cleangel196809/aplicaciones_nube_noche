# ADR 002 — Sondas y actualización progresiva de catálogo

**Estado** Aceptada para el entorno de laboratorio

**Fecha** 9 de diciembre de 2026

**Acciones** A01 · Catálogo y A12 · Integración

El contrato del grupo exige que las peticiones lleguen a réplicas listas durante actualizaciones. Se configura un Deployment de tres réplicas con `maxUnavailable: 0` y `maxSurge: 1`. El Service ClusterIP envía tráfico a los destinos listos. Startup y liveness verifican el proceso; readiness comprueba la base. Durante una caída de PostgreSQL, el kubelet puede retirar los pods del Service sin reiniciar procesos sanos.

Una sustitución simultánea eliminaría la capacidad disponible durante el reinicio. Azul-verde permitiría validar un grupo completo antes de conmutar a costa de sostener dos grupos de réplicas. RollingUpdate demanda temporalmente recursos para un pod adicional y requiere que la versión nueva siga siendo compatible con el esquema y el contrato mientras coexisten.

La demostración se hace con tráfico desde un cliente dentro del clúster. El registro de rollout debe mostrar el resultado de `rollout status`, `rollout undo`, las respuestas del cliente y el regreso a tres réplicas listas.
