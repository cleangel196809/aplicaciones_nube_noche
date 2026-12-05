#!/usr/bin/env bash
# Crea (solo si faltan) los Secret del sistema completo. Nada de esto vive en el repositorio:
# cada clave se genera AQUÍ, al desplegar, con 16 bytes aleatorios, y nunca se imprime.
#
#   keycloak-secret     contraseñas de los usuarios de prueba y secretos de los clientes
#   ms-pedidos-secret   el secreto con el que ms-pedidos pide SU token (client_credentials)
#   ms-pagos-secret     ídem para ms-pagos
#   bff-web-secret      ídem para bff-web
#   (y los de ms-confiabilidad, con su propio script)
#
# Es idempotente: si keycloak-secret ya existe, reutiliza sus valores. Así correr
# `make desplegar` dos veces no deja a un servicio con un secreto que el emisor ya no reconoce.
set -euo pipefail
NS="${NS:-mercadoandino}"
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"

aleatorio() { od -An -N16 -tx1 /dev/urandom | tr -d ' \n'; }
leer() { kubectl -n "$NS" get secret "$1" -o "jsonpath={.data.$2}" | base64 -d; }

CLAVES=(KEYCLOAK_CLAVE_ANA_CLIENTE KEYCLOAK_CLAVE_PABLO_SINAMBITO KEYCLOAK_CLAVE_OLGA_OPERADORA
        KEYCLOAK_SECRETO_MS_PEDIDOS KEYCLOAK_SECRETO_MS_PAGOS KEYCLOAK_SECRETO_BFF_WEB)
declare -A valor
if kubectl -n "$NS" get secret keycloak-secret >/dev/null 2>&1; then
  for k in "${CLAVES[@]}"; do valor[$k]="$(leer keycloak-secret "$k")"; done
else
  args=()
  for k in "${CLAVES[@]}"; do valor[$k]="$(aleatorio)"; args+=("--from-literal=$k=${valor[$k]}"); done
  kubectl -n "$NS" create secret generic keycloak-secret "${args[@]}" >/dev/null
  echo "Secret keycloak-secret creado"
fi

# Cada servicio recibe SOLO su secreto (mínimo privilegio): pedidos no conoce el de pagos
crear_si_falta() {  # nombre  variable  valor
  if ! kubectl -n "$NS" get secret "$1" >/dev/null 2>&1; then
    kubectl -n "$NS" create secret generic "$1" "--from-literal=$2=$3" >/dev/null
    echo "Secret $1 creado"
  fi
}
crear_si_falta ms-pedidos-secret PEDIDOS_CLIENTE_SECRETO "${valor[KEYCLOAK_SECRETO_MS_PEDIDOS]}"
crear_si_falta ms-pagos-secret PAGOS_CLIENTE_SECRETO "${valor[KEYCLOAK_SECRETO_MS_PAGOS]}"
crear_si_falta bff-web-secret BFF_CLIENTE_SECRETO "${valor[KEYCLOAK_SECRETO_BFF_WEB]}"

NS="$NS" bash "$RAIZ/servicios/ms-confiabilidad/scripts/crear_secretos.sh"
echo "Secretos listos (ninguna clave se muestra)"
