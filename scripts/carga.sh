#!/usr/bin/env bash
# Corre Locust en un contenedor DENTRO de la red "kind": entra por el perímetro (Traefik, NodePort 30080)
# como un cliente más, sin pasar por el reenvío de puertos de Docker Desktop (que en Windows mete ruido
# en la latencia). Después resume el informe frente al SLO con scripts/resumen_carga.sh.
#
#   bash scripts/carga.sh [usuarios] [duración] [prefijo] [clases de usuario...]
#   bash scripts/carga.sh 200 3m carga                  # lo que hace make carga
#   bash scripts/carga.sh 50 30s e2e_carga Comprador    # la verificación 12 de scripts/e2e-k8s.sh
#
# Deja en reportes/: <prefijo>.html (informe de Locust), <prefijo>_stats.csv, <prefijo>_resumen.txt
# Con ESTRICTO=1 sale con código 1 si el p95 o el éxito no cumplen el SLO.
set -euo pipefail
USUARIOS="${1:-200}"
DURACION="${2:-3m}"
PREFIJO="${3:-carga}"
shift $(( $# < 3 ? $# : 3 ))
CLUSTER="${CLUSTER:-andino}"
LOCUST="${LOCUST:-locustio/locust:2.48.0}"
RAIZ="${RAIZ:-$(cd "$(dirname "$0")/.." && pwd)}"  # se puede pasar desde afuera, como en caos y e2e
# Ruta que entiende Docker: en Git Bash `pwd -W` da C:/...; en Linux no existe y sirve pwd
RAIZ_DOCKER="$(cd "$RAIZ" && (pwd -W 2>/dev/null || pwd))"
mkdir -p "$RAIZ/reportes" && chmod a+rwx "$RAIZ/reportes"  # el usuario de la imagen de Locust escribe ahí

# Los tokens viajan como variables de entorno (-e NOMBRE sin valor): no quedan en la línea de comandos
TOKEN_CLIENTE="$(bash "$RAIZ/scripts/token.sh" cliente)"
TOKEN_OPERADOR="$(bash "$RAIZ/scripts/token.sh" operador)"
export TOKEN_CLIENTE TOKEN_OPERADOR

echo ">> Locust: $USUARIOS usuarios durante $DURACION contra http://$CLUSTER-control-plane:30080 ${*:+(solo $*)}"
# Locust sale con 1 si hubo alguna falla: el veredicto lo da el resumen, por eso || true
MSYS_NO_PATHCONV=1 docker run --rm --network kind \
  -v "$RAIZ_DOCKER/tests/carga:/mnt/locust:ro" -v "$RAIZ_DOCKER/reportes:/mnt/reportes" \
  -e TOKEN_CLIENTE -e TOKEN_OPERADOR "$LOCUST" \
  -f /mnt/locust/locustfile.py --headless -u "$USUARIOS" -r "$(( USUARIOS < 20 ? USUARIOS : 20 ))" -t "$DURACION" \
  --host "http://$CLUSTER-control-plane:30080" --csv "/mnt/reportes/$PREFIJO" --html "/mnt/reportes/$PREFIJO.html" \
  --only-summary "$@" > "$RAIZ/reportes/$PREFIJO.log" 2>&1 || true

USUARIOS="$USUARIOS" DURACION="$DURACION" bash "$RAIZ/scripts/resumen_carga.sh" "$RAIZ/reportes/${PREFIJO}_stats.csv" \
  | tee "$RAIZ/reportes/${PREFIJO}_resumen.txt"
