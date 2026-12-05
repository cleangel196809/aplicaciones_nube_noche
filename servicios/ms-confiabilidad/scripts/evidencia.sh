#!/usr/bin/env bash
# Evidencias de la ficha A06 (401, 403, 2xx, 409, 404, 204, 503): curl reales contra el servicio en marcha.
#
# Antes, en dos terminales dentro de servicios/ms-confiabilidad:
#   uv run python scripts/jwks_local.py                                  # emulador de Keycloak (JWKS + tokens)
#   CONFIABILIDAD_ENTORNO=dev uv run uvicorn app.main:app --port 8005     # el servicio, con seguridad ACTIVA
# Con el Keycloak real (A08) basta con cambiar KC por http://localhost:8090 y pedir los tokens con scripts/token.sh.
set -u
API=${API:-http://localhost:8005}
KC=${KC:-http://localhost:8090}
OPERADOR=$(curl -s "$KC/token/operador")     # leer + escribir
SOLO_LEER=$(curl -s "$KC/token/solo-leer")   # solo leer
EXPIRADO=$(curl -s "$KC/token/expirado")     # firma válida pero vencido

# Muestra el comando, la línea de estado, las cabeceras que importan y el cuerpo (token abreviado)
paso() {
  local titulo="$1"; shift
  echo; echo "### $titulo"; echo "\$ curl $*" | sed -E 's/(Bearer )[A-Za-z0-9._-]{12}[A-Za-z0-9._-]*/\1<TOKEN>/'
  curl -s -i "$@" | tr -d '\r' | grep -iE '^(HTTP/|www-authenticate|location|x-total-count|retry-after|x-request-id|\{|\[|$)' | grep -v '^$'
}
JSON='-H Content-Type:application/json'
CUERPO='{"nombre":"cadena-compra","slo":0.995,"servicios":[{"nombre":"bff-web","disponibilidad":0.999},{"nombre":"ms-pedidos","disponibilidad":0.999},{"nombre":"ms-catalogo","disponibilidad":0.999},{"nombre":"ms-inventario","disponibilidad":0.999},{"nombre":"ms-pagos","disponibilidad":0.999}]}'

paso "401 - sin token" -X POST $API/api/v1/escenarios $JSON -d "$CUERPO"
paso "401 - token vencido" -H "Authorization: Bearer $EXPIRADO" $API/api/v1/escenarios
paso "403 - token valido pero solo con confiabilidad:leer" -X POST $API/api/v1/escenarios $JSON -H "Authorization: Bearer $SOLO_LEER" -d "$CUERPO"
paso "201 - crear (Location + resultado calculado)" -X POST $API/api/v1/escenarios $JSON -H "Authorization: Bearer $OPERADOR" -d "$CUERPO"
paso "409 - mismo nombre otra vez" -X POST $API/api/v1/escenarios $JSON -H "Authorization: Bearer $OPERADOR" -d "$CUERPO"
paso "200 - listar (X-Total-Count)" -H "Authorization: Bearer $OPERADOR" "$API/api/v1/escenarios?limite=10"
paso "200 - PATCH de replicas: pagos con 2 replicas (baja la indisponibilidad)" -X PATCH $API/api/v1/escenarios/1 $JSON -H "Authorization: Bearer $OPERADOR" -d '{"replicas":{"ms-pagos":2}}'
paso "200 - PATCH del SLO (cambia cumple_slo)" -X PATCH $API/api/v1/escenarios/1 $JSON -H "Authorization: Bearer $OPERADOR" -d '{"slo":0.999}'
paso "422 - cuerpo invalido (slo > 1)" -X PUT $API/api/v1/escenarios/1 $JSON -H "Authorization: Bearer $OPERADOR" -d '{"nombre":"x","slo":1.5,"servicios":[{"nombre":"a","disponibilidad":0.9}]}'
paso "200 - calculo del Parcial 1 (exige confiabilidad:leer)" -X POST $API/api/v1/disponibilidad/paralelo $JSON -H "Authorization: Bearer $SOLO_LEER" -d '{"disponibilidad":0.999,"replicas":2}'
paso "204 - DELETE fisico" -X DELETE -H "Authorization: Bearer $OPERADOR" $API/api/v1/escenarios/1
paso "404 - ya no existe" -H "Authorization: Bearer $OPERADOR" $API/api/v1/escenarios/1
paso "200 - /health/ready (toca la base)" $API/health/ready
echo; echo "### /metrics (las tres metricas propias)"; echo "\$ curl $API/metrics | grep confiabilidad_"
curl -s $API/metrics | grep -E '^confiabilidad_(escenarios_calculados_total|calculo_duracion_segundos_count|escenarios_guardados)'
