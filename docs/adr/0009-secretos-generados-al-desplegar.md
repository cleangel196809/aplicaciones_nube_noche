# ADR-0009 · Secretos generados al desplegar, nunca en el repositorio ni en la imagen

- **Estado:** aceptada · **Fecha:** 2026-12-05 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** ADR-0006 (Keycloak simulado), ADR-0007 (client_credentials)

## Contexto

Un secreto versionado o dentro de una capa de imagen deja F1 en «Insuficiente» y obliga a rotarlo
(borrar el archivo no lo saca del historial). Aun así el sistema necesita contraseñas de los
usuarios de prueba, secretos de los clientes de servicio y la contraseña de la base de
ms-confiabilidad, y el revisor no debe tener que inventarlas a mano.

## Decisión

Elegí **generar cada secreto en el momento de desplegar** (`scripts/crear_secretos.sh`, que llama
`make desplegar`: 16 bytes aleatorios de `/dev/urandom` por clave, nunca impresos) frente a un
Secret de ejemplo versionado o a Sealed Secrets, porque el requisito era cero secretos en Git y
en las imágenes sin agregar otra plataforma al clúster.

- Es idempotente: si `keycloak-secret` ya existe, reutiliza sus valores. Correr `make desplegar`
  dos veces no deja a un servicio con un secreto que el emisor ya no reconoce.
- Mínimo privilegio: cada servicio recibe solo el suyo (pedidos no conoce el de pagos).
- Los valores llegan como variables de entorno desde el Secret (`envFrom` con `secretRef`), nunca
  como `ENV` del Dockerfile. `secret.ejemplo.yaml` documenta los NOMBRES de las claves, sin valores.

## Consecuencias

- `docker history` de las siete imágenes no muestra ningún secreto, y el verificador del docente
  (`scripts/verificar_estructura.sh`) pasa en la etapa «reglas» de cada push.
- **Costo:** en kind los Secret quedan en etcd solo en base64 (sin cifrado en reposo) y quien tenga
  `get secret` en el namespace los lee; además, cada clúster nuevo tiene secretos distintos.
  **Mitigación:** el clúster es local y escucha solo en 127.0.0.1; para producción queda como deuda
  declarada cifrado en reposo y un gestor externo (lista de producción, `docs/PRODUCCION.md`).

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Secret YAML con valores en el repo | Prohibido: el secreto queda en el historial para siempre |
| Sealed Secrets | Necesita un controlador y su CRD; tiene sentido con GitOps, que está fuera de alcance |
| External Secrets + Vault | Otra plataforma entera que operar para un clúster local |
| `.env` copiado a mano | El revisor tendría que inventar claves: falla «de cero a clúster sin preguntar» |
