# ADR 001 — Base compartida para las réplicas de catálogo

**Estado** Aceptada para el entorno de laboratorio

**Fecha** 9 de diciembre de 2026

**Acción** A01 · ms-catalogo

En P2 el catálogo usaba SQLite para persistir los productos. En kind, una petición de escritura y la siguiente lectura pueden llegar a procesos distintos. También necesitamos reemplazar un pod durante una actualización sin perder sus datos.

Las tres réplicas consultan la misma instancia de PostgreSQL. Kubernetes inyecta la URL desde `ms-catalogo-secret`; PostgreSQL almacena datos en un PVC. El esquema y la carga semilla se serializan con un bloqueo transaccional al arrancar. La clave primaria de SKU y el manejo del conflicto concurrente conservan el 409 público. SQLite sigue disponible para desarrollo local y pruebas rápidas.

Montar un SQLite independiente por pod daría resultados distintos según la réplica. Un archivo SQLite común exige garantías de bloqueo y montaje que dependen del almacenamiento. PostgreSQL centraliza la consistencia y añade una dependencia operativa. La instancia única del laboratorio sigue siendo un punto de fallo. Una caída deja los pods no disponibles y la sonda de vida sigue respondiendo.

La prueba `tests/test_p3_postgres.py` abre conexiones independientes, compite por el mismo SKU y comprueba la lectura consistente. La prueba de kind sobre caída de base verifica readiness y el contador de reinicios.
