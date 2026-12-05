#!/usr/bin/env bash
# Resume el informe de Locust (reportes/carga_stats.csv): p50, p95 y p99 de cada recorrido frente al SLO
# de la semana 6 (p95 ≤ 300 ms y 99,5 % de éxito).
#
#   bash scripts/resumen_carga.sh reportes/carga_stats.csv
#   ESTRICTO=1 bash scripts/resumen_carga.sh ...    # sale con código 1 si no se cumple el SLO
#
# La última línea es el veredicto en una frase, la que va al informe y a la sustentación.
set -euo pipefail
CSV="${1:-reportes/carga_stats.csv}"
SLO_P95_MS="${SLO_P95_MS:-300}"
SLO_EXITO="${SLO_EXITO:-99.5}"
USUARIOS="${USUARIOS:-200}"
DURACION="${DURACION:-3m}"
[ -f "$CSV" ] || { echo "No existe $CSV: primero corra make carga" >&2; exit 2; }

# Las columnas se buscan por nombre en la cabecera: no dependen del orden de la versión de Locust
awk -F, -v slo="$SLO_P95_MS" -v exito_min="$SLO_EXITO" -v usuarios="$USUARIOS" -v duracion="$DURACION" '
function num(v) { return (v == "N/A" || v == "") ? 0 : v + 0 }
NR == 1 {
  for (i = 1; i <= NF; i++) { gsub(/"/, "", $i); col[$i] = i }
  printf "%-36s %10s %7s %7s %7s %7s %8s  %s\n", "Recorrido", "Peticiones", "Fallas", "p50 ms", "p95 ms", "p99 ms", "Exito %", "p95 frente al SLO"
  next
}
{
  gsub(/"/, "")
  nombre = ($(col["Type"]) == "" ? "" : $(col["Type"]) " ") $(col["Name"])
  sub(/^GET GET /, "GET ", nombre); sub(/^POST POST /, "POST ", nombre)
  n = num($(col["Request Count"])); f = num($(col["Failure Count"]))
  p50 = num($(col["50%"])); p95 = num($(col["95%"])); p99 = num($(col["99%"]))
  exito = (n > 0) ? 100 * (n - f) / n : 0
  marca = (p95 <= slo) ? "cumple" : "NO cumple"
  if ($(col["Name"]) == "Aggregated") {
    total = n; fallas = f; g50 = p50; g95 = p95; g99 = p99; gexito = exito; rps = num($(col["Requests/s"]))
    printf "%s\n", "------------------------------------------------------------------------------------------------"
    nombre = "Total"
  }
  printf "%-36s %10d %7d %7d %7d %7d %8.2f  %s\n", nombre, n, f, p50, p95, p99, exito, marca
}
END {
  if (total == 0) { print "El informe no tiene peticiones"; exit 3 }
  ok_lat = (g95 <= slo); ok_exito = (gexito >= exito_min)
  printf "\nVeredicto: p50 %d ms, p95 %d ms y p99 %d ms con %s usuarios durante %s (%d peticiones, %.1f por segundo): ", g50, g95, g99, usuarios, duracion, total, rps
  printf "p95 %s el SLO de %d ms y el éxito de %.2f %% %s el %s %%\n", (ok_lat ? "CUMPLE" : "NO CUMPLE"), slo, gexito, (ok_exito ? "cumple" : "NO cumple"), exito_min
  exit (ok_lat && ok_exito) ? 0 : 1
}' "$CSV" && estado=0 || estado=$?

[ "$estado" -le 1 ] || exit "$estado"
if [ "$estado" = 1 ] && [ "${ESTRICTO:-0}" = 1 ]; then exit 1; fi
exit 0
