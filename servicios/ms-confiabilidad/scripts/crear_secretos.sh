#!/usr/bin/env bash
# Crea los Secret de ms-confiabilidad en el clúster (solo los que falten).
#
# La contraseña de PostgreSQL se genera AQUÍ, al desplegar: nunca está en el repositorio,
# ni en la imagen, ni se imprime en la consola. Es idempotente: si los Secret ya existen no
# los cambia (otra contraseña dejaría por fuera a la base que ya se inicializó con la primera).
set -euo pipefail
NS="${NS:-mercadoandino}"

if kubectl -n "$NS" get secret confiabilidad-bd-secret >/dev/null 2>&1; then
  # Ya existe: se reutiliza la misma clave para armar la URL (por si falta el otro Secret)
  clave="$(kubectl -n "$NS" get secret confiabilidad-bd-secret -o jsonpath='{.data.POSTGRES_PASSWORD}' | base64 -d)"
else
  # 16 bytes aleatorios en hexadecimal = 32 caracteres (od lee exactamente 16 bytes: sin SIGPIPE)
  clave="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  kubectl -n "$NS" create secret generic confiabilidad-bd-secret \
    --from-literal=POSTGRES_PASSWORD="$clave" >/dev/null
  echo "Secret confiabilidad-bd-secret creado"
fi

if ! kubectl -n "$NS" get secret ms-confiabilidad-secret >/dev/null 2>&1; then
  kubectl -n "$NS" create secret generic ms-confiabilidad-secret \
    --from-literal=CONFIABILIDAD_URL_BD="postgresql+psycopg://confiabilidad:${clave}@confiabilidad-bd:5432/confiabilidad" \
    >/dev/null
  echo "Secret ms-confiabilidad-secret creado"
fi
echo "Secretos de ms-confiabilidad listos (la clave no se muestra)"
