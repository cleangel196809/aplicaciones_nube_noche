#!/usr/bin/env bash
# Imprime un token de acceso pedido al emisor por el perímetro (Traefik), como lo haría la app.
#   scripts/token.sh cliente     → ana.cliente   (pedidos:crear, pedidos:leer, pedidos:cancelar)
#   scripts/token.sh sin-ambito  → pablo.sinambito (token válido, sin ningún ámbito: para el 403)
#   scripts/token.sh operador    → olga.operadora (catálogo, inventario, pagos y confiabilidad)
# La contraseña se lee del Secret del clúster en el momento: no está en ningún archivo.
set -euo pipefail
NS="${NS:-mercadoandino}"
BASE="${BASE:-http://127.0.0.1:8080}"
case "${1:-cliente}" in
  cliente)    usuario=ana.cliente;     campo=KEYCLOAK_CLAVE_ANA_CLIENTE ;;
  sin-ambito) usuario=pablo.sinambito; campo=KEYCLOAK_CLAVE_PABLO_SINAMBITO ;;
  operador)   usuario=olga.operadora;  campo=KEYCLOAK_CLAVE_OLGA_OPERADORA ;;
  *) echo "uso: $0 cliente|sin-ambito|operador" >&2; exit 2 ;;
esac
clave="$(kubectl -n "$NS" get secret keycloak-secret -o "jsonpath={.data.$campo}" | base64 -d)"
# --data-urlencode para que ningún carácter de la clave rompa el formulario; -f falla con 4xx/5xx
respuesta="$(curl -sS -f -X POST "$BASE/realms/mercadoandino/protocol/openid-connect/token" \
  --data-urlencode grant_type=password --data-urlencode client_id=app-web \
  --data-urlencode "username=$usuario" --data-urlencode "password=$clave")"
# Sin jq ni Python: el access_token es lo que va entre las comillas después de "access_token":"
printf '%s' "$respuesta" | sed -E 's/.*"access_token":"([^"]+)".*/\1/'
