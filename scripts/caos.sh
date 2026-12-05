#!/usr/bin/env bash
# Experimentos de caos con método: hipótesis, alcance, inyección, observación y conclusión.
#
#   make caos        (o: bash scripts/caos.sh)       → registro en reportes/caos.md
#
# E1. Se cae una réplica de ms-pedidos con carga (kubectl delete pod). Se mide la disponibilidad real
#     de la compra y se compara con la que calcula ms-confiabilidad (A06) para el sistema desplegado.
# E2. ms-inventario se queda sin réplicas. Hipótesis del enunciado: el pedido responde 503 en menos
#     de 1 s, el circuito se abre y, cuando inventario vuelve, la compra se recupera sola.
# E3. Se cae una réplica de ms-confiabilidad (A06) con operadores calculando y guardando escenarios.
#     Se compara la disponibilidad medida con la que el propio servicio calcula para sus réplicas.
#
# La carga es Locust dentro de la red de kind (como en scripts/carga.sh) y su historial por segundo
# (--csv-full-history) da el éxito y el p95 de cada fase: antes, durante y después de la inyección.
set -uo pipefail
NS="${NS:-mercadoandino}"
BASE="${BASE:-http://127.0.0.1:8080}"
CLUSTER="${CLUSTER:-andino}"
LOCUST="${LOCUST:-locustio/locust:2.48.0}"
SLO_P95_MS="${SLO_P95_MS:-300}"
RAIZ="${RAIZ:-$(cd "$(dirname "$0")/.." && pwd)}"
RAIZ_DOCKER="$(cd "$RAIZ" && (pwd -W 2>/dev/null || pwd))"
REPORTES="$RAIZ/reportes"
REGISTRO="$REPORTES/caos.md"
mkdir -p "$REPORTES" && chmod a+rwx "$REPORTES"

k() { kubectl -n "$NS" "$@"; }
md() { printf '%s\n' "$*" | tee -a "$REGISTRO"; }  # al registro y a la pantalla
hex() { od -An -N"$1" -tx1 /dev/urandom | tr -d ' \n'; }
reinicios() { k get pods -l "app=$1" -o jsonpath='{range .items[*]}{.status.containerStatuses[0].restartCount}{"\n"}{end}' | awk '{s+=$1} END{print s+0}'; }

# Los tokens de Keycloak viven 5 minutos: se piden otra vez antes de cada experimento
renovar_tokens() {
  TOKEN_CLIENTE="$(bash "$RAIZ/scripts/token.sh" cliente)" || { echo "No se pudo pedir el token de ana.cliente" >&2; exit 1; }
  TOKEN_OPERADOR="$(bash "$RAIZ/scripts/token.sh" operador)" || { echo "No se pudo pedir el token de olga.operadora" >&2; exit 1; }
  export TOKEN_CLIENTE TOKEN_OPERADOR
}
renovar_tokens

# Locust en segundo plano: nombre segundos usuarios [clase de usuario, por defecto Comprador]
locust_de_fondo() {
  rm -f "$REPORTES/$1"_*.csv "$REPORTES/$1.html"
  MSYS_NO_PATHCONV=1 docker run -d --rm --name "$1" --network kind \
    -v "$RAIZ_DOCKER/tests/carga:/mnt/locust:ro" -v "$RAIZ_DOCKER/reportes:/mnt/reportes" \
    -e TOKEN_CLIENTE -e TOKEN_OPERADOR "$LOCUST" \
    -f /mnt/locust/locustfile.py --headless -u "$3" -r "$3" -t "${2}s" \
    --host "http://$CLUSTER-control-plane:30080" --csv "/mnt/reportes/$1" --csv-full-history \
    --html "/mnt/reportes/$1.html" --only-summary "${4:-Comprador}" >/dev/null
}
esperar_locust() { docker wait "$1" >/dev/null 2>&1; sleep 2; }

# Tabla por fase con el historial de Locust: csv t_inyeccion t_fin_de_la_falla
fases() {
  md "| Fase | Peticiones | Fallas | Éxito | p95 más alto (ventana de 10 s) |"
  md "|---|---:|---:|---:|---:|"
  awk -F, -v ti="$1" -v tf="$2" '
    NR == 1 { for (i = 1; i <= NF; i++) { gsub(/"/, "", $i); c[$i] = i }; next }
    { gsub(/"/, "") }
    $(c["Name"]) != "Aggregated" { next }
    {
      t = $(c["Timestamp"]) + 0; n = $(c["Total Request Count"]) + 0; f = $(c["Total Failure Count"]) + 0
      p = $(c["95%"]); fase = (t < ti) ? 1 : (t <= tf + 10 ? 2 : 3)
      if (!(fase in ini)) { ini[fase] = n_prev; fini[fase] = f_prev }
      fin[fase] = n; ffin[fase] = f; if (p != "N/A" && p + 0 > p95[fase]) p95[fase] = p + 0
      n_prev = n; f_prev = f
    }
    END {
      split("antes|durante la falla (+10 s)|después", nombre, "|")
      for (x = 1; x <= 3; x++) {
        n = fin[x] - ini[x]; f = ffin[x] - fini[x]
        printf "| %s | %d | %d | %.2f %% | %d ms |\n", nombre[x], n, f, (n > 0 ? 100 * (n - f) / n : 0), p95[x]
      }
    }' "$3" | tee -a "$REGISTRO"
}

# Totales del experimento: csv → "peticiones fallas"
totales() { awk -F, 'NR == 1 { for (i = 1; i <= NF; i++) { gsub(/"/, "", $i); c[$i] = i }; next }
                     { gsub(/"/, "") } $(c["Name"]) == "Aggregated" { print $(c["Request Count"]), $(c["Failure Count"]) }' "$1"; }

# Servicios y spans con error de una traza en Tempo (consulta desde un pod que ya existe: sin kubectl run)
traza() {
  k exec deploy/ms-pedidos -c api -- python -c "
import json, urllib.request as u
datos = json.load(u.urlopen('http://tempo:3200/api/traces/$1'))
servicios, errores, spans = set(), 0, 0
def recorrer(x):
    global errores, spans
    if isinstance(x, dict):
        if x.get('key') == 'service.name':
            servicios.add(x['value'].get('stringValue'))
        if 'spanId' in x:
            spans += 1
            if str(x.get('status', {}).get('code', '')) in ('2', 'STATUS_CODE_ERROR'):
                errores += 1
        for v in x.values(): recorrer(v)
    elif isinstance(x, list):
        for v in x: recorrer(v)
recorrer(datos)
print(f'{spans} spans de {len(servicios)} servicios ({\", \".join(sorted(servicios))}); {errores} con error')
" 2>/dev/null | tr -d '\r'
}
esperar_traza() {  # id → espera a que Tempo la tenga
  local r="" i
  for i in $(seq 1 12); do r="$(traza "$1")"; [ -n "$r" ] && break; sleep 5; done
  echo "${r:-no apareció en Tempo}"
}

: > "$REGISTRO"
md "# Registro de experimentos de caos · MercadoAndino"
md ""
md "- Fecha: $(date '+%Y-%m-%d %H:%M:%S %z') · contexto \`$(kubectl config current-context)\` · namespace \`$NS\`"
md "- Carga: Locust ($LOCUST) dentro de la red de kind, usuarios *Comprador* (catálogo, fichas y compra) por el perímetro."
md "- SLO de la semana 6: p95 ≤ ${SLO_P95_MS} ms y 99,5 % de éxito."

# ═════════════════════════ E1 · una réplica de ms-pedidos se cae con carga ═════════════════════════
DURACION_E1=90; USUARIOS_E1=40
victima="$(k get pods -l app=ms-pedidos -o jsonpath='{.items[0].metadata.name}')"
reinicios_antes="$(reinicios ms-pedidos)"
md ""
md "## E1 · Se cae una réplica de ms-pedidos con carga"
md ""
md "**Hipótesis.** Si se borra una de las tres réplicas de ms-pedidos con $USUARIOS_E1 compradores activos, la compra"
md "sigue respondiendo (éxito ≥ 99,5 %), el p95 no pasa de ${SLO_P95_MS} ms y Kubernetes repone el pod en menos de"
md "60 s, sin que nadie intervenga."
md ""
md "**Alcance.** Un pod (\`$victima\`) de los tres de ms-pedidos; $USUARIOS_E1 usuarios durante ${DURACION_E1} s. El resto"
md "del sistema no se toca. Radio de impacto esperado: las peticiones que estaban dentro de ese pod."
md ""
locust_de_fondo caos_e1 "$DURACION_E1" "$USUARIOS_E1"
t0="$(date +%s)"
sleep 30
t_iny="$(date +%s)"
k delete pod "$victima" --wait=false >/dev/null
md "**Inyección.** \`kubectl delete pod $victima --wait=false\` a los $((t_iny - t0)) s de carga."
# Traza de una compra durante la falla: traceparent propio para encontrarla en Tempo
traza_e1="$(hex 16)"
curl -s -o /dev/null --max-time 5 -X POST "$BASE/bff/v1/compras" -H "Authorization: Bearer $TOKEN_CLIENTE" \
  -H 'Content-Type: application/json' -H "traceparent: 00-$traza_e1-$(hex 8)-01" \
  -d '{"sku":"CAF-001","unidades":1,"medio_pago":"tarjeta"}'
# Repuesta = tres listas y ninguna es la víctima
until [ "$(k get deploy ms-pedidos -o jsonpath='{.status.readyReplicas}')" = 3 ] && \
      ! k get pods -l app=ms-pedidos --no-headers 2>/dev/null | awk '$2 == "1/1" {print $1}' | grep -qx "$victima"; do
  [ $(( $(date +%s) - t_iny )) -gt 120 ] && break
  sleep 1
done
t_rep="$(date +%s)"
esperar_locust caos_e1
t_fin="$(date +%s)"
read -r n_e1 f_e1 <<< "$(totales "$REPORTES/caos_e1_stats.csv")"
md ""
md "**Observación.**"
md ""
fases "$t_iny" "$t_rep" "$REPORTES/caos_e1_stats_history.csv"
md ""
md "- La réplica volvió a estar lista $((t_rep - t_iny)) s después del borrado; pods ahora: $(k get pods -l app=ms-pedidos --no-headers | awk '{print $1}' | tr '\n' ' ')"
md "- RESTARTS de ms-pedidos: antes $reinicios_antes, después $(reinicios ms-pedidos) (borrar un pod no es reiniciar: es reemplazar)."
md "- Traza de una compra durante la falla (\`$traza_e1\`): $(esperar_traza "$traza_e1")"

# Disponibilidad medida frente a la calculada por ms-confiabilidad (A06, criterio F5)
ventana=$(( t_fin - t0 )); caida=$(( t_rep - t_iny ))
medida="$(awk -v n="$n_e1" -v f="$f_e1" 'BEGIN{ printf "%.6f", (n > 0) ? (n - f) / n : 0 }')"
# Disponibilidad media de UNA réplica de pedidos en la ventana: una de tres estuvo fuera "caida" segundos
a_replica="$(awk -v c="$caida" -v v="$ventana" 'BEGIN{ printf "%.6f", 1 - c / (3 * v) }')"
escenario="$(printf '{"nombre":"caos-e1-%s","slo":0.995,"servicios":[{"nombre":"bff-web","disponibilidad":1.0,"replicas":3},{"nombre":"ms-pedidos","disponibilidad":%s,"replicas":3},{"nombre":"ms-catalogo","disponibilidad":1.0,"replicas":3},{"nombre":"ms-inventario","disponibilidad":1.0,"replicas":3},{"nombre":"ms-pagos","disponibilidad":1.0,"replicas":3}]}' "$t_fin" "$a_replica")"
respuesta="$(curl -s --max-time 10 -X POST "$BASE/api/v1/escenarios" -H "Authorization: Bearer $TOKEN_OPERADOR" \
  -H 'Content-Type: application/json' -d "$escenario")"
calculada="$(printf '%s' "$respuesta" | grep -o '"disponibilidad_total":[0-9.eE+-]*' | cut -d: -f2)"
porcentaje="$(printf '%s' "$respuesta" | grep -o '"porcentaje":"[^"]*"' | cut -d'"' -f4)"
presupuesto="$(curl -s --max-time 10 -X POST "$BASE/api/v1/presupuesto-error" -H "Authorization: Bearer $TOKEN_OPERADOR" \
  -H 'Content-Type: application/json' -d '{"slo":0.995}' | grep -o '"presupuesto_minutos":[0-9.]*' | cut -d: -f2)"
md ""
md "**Disponibilidad medida frente a la calculada (A06).**"
md ""
md "- Medida por Locust en los ${ventana} s del experimento: $n_e1 peticiones, $f_e1 fallas → **$(awk -v m="$medida" 'BEGIN{printf "%.4f", m * 100}') %**."
md "- Una réplica de pedidos estuvo fuera ${caida} s de ${ventana} s: disponibilidad media por réplica $a_replica."
md "- ms-confiabilidad (POST /api/v1/escenarios, guardado como \`caos-e1-$t_fin\`) calcula para la cadena"
md "  bff-web → ms-pedidos → (ms-catalogo, ms-inventario) → ms-pagos, tres réplicas cada uno: **${porcentaje:-sin respuesta}** (${calculada:-?})."
md "- Presupuesto de error del SLO 99,5 % (POST /api/v1/presupuesto-error): ${presupuesto:-?} minutos al mes."
md "- Lectura: la fórmula supone fallas independientes y conmutación instantánea entre réplicas. La diferencia con"
md "  lo medido son las peticiones que estaban dentro del pod borrado o en conexiones abiertas hacia él: el costo real"
md "  de conmutar, que el modelo no ve."

if awk -v n="$n_e1" -v f="$f_e1" 'BEGIN{ exit !(n > 0 && (n - f) / n >= 0.995) }' && [ "$caida" -le 60 ]; then
  md ""
  md "**Conclusión.** Hipótesis CONFIRMADA en disponibilidad y reposición: el sistema absorbió la pérdida de un tercio"
  md "de la capacidad de pedidos y Kubernetes repuso la réplica en ${caida} s. Revise el p95 de la fase \"durante\" frente a ${SLO_P95_MS} ms."
else
  md ""
  md "**Conclusión.** Hipótesis REFUTADA: éxito $(awk -v m="$medida" 'BEGIN{printf "%.3f", m * 100}') % o reposición de ${caida} s. Hay que corregir el diseño antes de seguir."
fi

# ═══════════════════════ E2 · ms-inventario se queda sin réplicas ═══════════════════════
DURACION_E2=100; USUARIOS_E2=30
reinicios_antes="$(reinicios ms-pedidos)"
md ""
md "## E2 · ms-inventario se queda sin réplicas"
md ""
md "**Hipótesis.** Si ms-inventario deja de responder, la compra responde 503 en menos de 1 s (no se queda colgada),"
md "el circuito de ms-pedidos hacia inventario se abre, el catálogo del canal sigue respondiendo degradado"
md "(disponible=null, degradado=true) y, cuando"
md "inventario vuelve, la compra se recupera sola en menos de 30 s sin reiniciar nada."
md ""
md "**Alcance.** Deployment ms-inventario completo (3 → 0 réplicas) durante unos 30 s; $USUARIOS_E2 compradores en Locust."
md ""
renovar_tokens
locust_de_fondo caos_e2 "$DURACION_E2" "$USUARIOS_E2"
sleep 20
t_iny="$(date +%s)"
k scale deploy/ms-inventario --replicas=0 >/dev/null
md "**Inyección.** \`kubectl scale deploy/ms-inventario --replicas=0\` a los 20 s de carga."
k wait --for=delete pod -l app=ms-inventario --timeout=90s >/dev/null 2>&1
t_sin_pods="$(date +%s)"
sleep 3
# Sondas directas durante la caída: tiempo y código de cada compra; la primera con traza propia
traza_e2="$(hex 16)"
sondas=""; peor=0
for i in 1 2 3 4 5 6; do
  extra=(); [ "$i" = 1 ] && extra=(-H "traceparent: 00-$traza_e2-$(hex 8)-01")
  r="$(curl -s -o "$REPORTES/.cuerpo" -w '%{http_code} %{time_total}' --max-time 10 -X POST "$BASE/bff/v1/compras" \
       -H "Authorization: Bearer $TOKEN_CLIENTE" -H 'Content-Type: application/json' "${extra[@]}" \
       -d '{"sku":"CHO-001","unidades":1,"medio_pago":"pse"}')"
  sondas+="  - compra $i → ${r%% *} en ${r##* } s: $(cat "$REPORTES/.cuerpo")"$'\n'
  peor="$(awk -v a="$peor" -v b="${r##* }" 'BEGIN{print (b > a) ? b : a}')"
done
catalogo="$(curl -s --max-time 10 "$BASE/bff/v1/catalogo?categoria=bebidas")"
ficha="$(curl -s -w ' → %{http_code} en %{time_total} s' --max-time 10 "$BASE/bff/v1/fichas/CAF-001")"
circuitos=""
for pod in $(k get pods -l app=ms-pedidos -o jsonpath='{.items[*].metadata.name}'); do
  estado="$(k exec "$pod" -c api -- python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8003/diagnostico').read().decode())" 2>/dev/null | grep -o '"ms-inventario":"[a-z-]*"' | cut -d'"' -f4)"
  circuitos+="$pod=${estado:-?} "
done
sleep 15
t_vuelta="$(date +%s)"
k scale deploy/ms-inventario --replicas=3 >/dev/null
k rollout status deploy/ms-inventario --timeout=180s >/dev/null
t_listo="$(date +%s)"
recuperada=""
while [ $(( $(date +%s) - t_listo )) -lt 60 ]; do
  codigo="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 -X POST "$BASE/bff/v1/compras" \
            -H "Authorization: Bearer $TOKEN_CLIENTE" -H 'Content-Type: application/json' \
            -d '{"sku":"CHO-001","unidades":1,"medio_pago":"pse"}')"
  [ "$codigo" = 201 ] && { recuperada="$(date +%s)"; break; }
  sleep 1
done
esperar_locust caos_e2
md ""
md "**Observación.**"
md ""
fases "$t_iny" "$t_vuelta" "$REPORTES/caos_e2_stats_history.csv"
md ""
md "- Los pods de inventario terminaron $((t_sin_pods - t_iny)) s después de la orden (preStop de 5 s y cierre ordenado)."
md "- Compras directas con inventario caído (la más lenta tardó ${peor} s):"
printf '%s' "$sondas" | tee -a "$REGISTRO"
md "- El catálogo del canal sigue respondiendo, degradado: \`$catalogo\`"
md "- La ficha de un producto necesita el número exacto: falla rápido y nombra al culpable: \`$ficha\`"
md "- Estado del circuito hacia ms-inventario en cada réplica de pedidos: $circuitos"
md "- Traza de la primera compra fallida (\`$traza_e2\`): $(esperar_traza "$traza_e2")"
md "- Inventario volvió a estar listo $((t_listo - t_vuelta)) s después de pedirle 3 réplicas; la compra respondió 201 $(( ${recuperada:-0} > 0 ? recuperada - t_listo : -1 )) s después (−1 = no se recuperó)."
md "- RESTARTS de ms-pedidos: antes $reinicios_antes, después $(reinicios ms-pedidos)."
rm -f "$REPORTES/.cuerpo"

if awk -v p="$peor" 'BEGIN{ exit !(p < 1.0) }' && [ -n "$recuperada" ] && [ $((recuperada - t_listo)) -le 30 ] \
   && [[ "$circuitos" == *open* ]] && [[ "$catalogo" == *'"degradado":true'* ]]    && [ "$reinicios_antes" = "$(reinicios ms-pedidos)" ]; then
  md ""
  md "**Conclusión.** Hipótesis CONFIRMADA: con inventario caído la compra falla rápido (503 en menos de 1 s, el"
  md "circuito abierto ni siquiera intenta la conexión), el catálogo se degrada en vez de fallar y el sistema se recupera"
  md "solo. Las fallas de la tabla son compras rechazadas a propósito, no cuelgues."
else
  md ""
  md "**Conclusión.** Hipótesis REFUTADA en algún punto (compra más lenta ${peor} s, circuitos: $circuitos). Ver la observación."
fi

# ═══════════════ E3 · una réplica de ms-confiabilidad se cae con carga (A06, criterio F5) ═══════════════
DURACION_E3=90; USUARIOS_E3=30
replicas_e3="$(k get deploy ms-confiabilidad -o jsonpath='{.spec.replicas}')"
victima="$(k get pods -l app=ms-confiabilidad -o jsonpath='{.items[0].metadata.name}')"
reinicios_antes="$(reinicios ms-confiabilidad)"
md ""
md "## E3 · Se cae una réplica de ms-confiabilidad con carga"
md ""
md "**Hipótesis.** Si se borra una de las $replicas_e3 réplicas de ms-confiabilidad con $USUARIOS_E3 operadores calculando y"
md "guardando escenarios, el servicio sigue respondiendo (éxito ≥ 99,5 %, p95 ≤ ${SLO_P95_MS} ms), Kubernetes repone la"
md "réplica en menos de 60 s y lo guardado por una réplica se sigue leyendo desde las otras (la base es aparte,"
md "ADR-0013). La disponibilidad medida debe quedar en el orden de la que el propio servicio calcula para sus réplicas."
md ""
md "**Alcance.** Un pod (\`$victima\`) de $replicas_e3 (mínimo del HPA: 3); usuarios *Operador* de Locust"
md "(POST /api/v1/disponibilidad/serie, guardar y leer escenarios) durante ${DURACION_E3} s. Los demás servicios no se tocan."
md ""
renovar_tokens
locust_de_fondo caos_e3 "$DURACION_E3" "$USUARIOS_E3" Operador
t0="$(date +%s)"
sleep 30
t_iny="$(date +%s)"
k delete pod "$victima" --wait=false >/dev/null
md "**Inyección.** \`kubectl delete pod $victima --wait=false\` a los $((t_iny - t0)) s de carga."
# Repuesta = tantas listas como antes y ninguna es la víctima
until [ "$(k get deploy ms-confiabilidad -o jsonpath='{.status.readyReplicas}')" -ge "$replicas_e3" ] 2>/dev/null && \
      ! k get pods -l app=ms-confiabilidad --no-headers 2>/dev/null | awk '$2 == "1/1" {print $1}' | grep -qx "$victima"; do
  [ $(( $(date +%s) - t_iny )) -gt 120 ] && break
  sleep 1
done
t_rep="$(date +%s)"
esperar_locust caos_e3
t_fin="$(date +%s)"
read -r n_e3 f_e3 <<< "$(totales "$REPORTES/caos_e3_stats.csv")"
md ""
md "**Observación.**"
md ""
fases "$t_iny" "$t_rep" "$REPORTES/caos_e3_stats_history.csv"
md ""
md '```text'
USUARIOS="$USUARIOS_E3" DURACION="${DURACION_E3}s" bash "$RAIZ/scripts/resumen_carga.sh" "$REPORTES/caos_e3_stats.csv" | tee -a "$REGISTRO"
md '```'
md ""
md "- La réplica volvió a estar lista $((t_rep - t_iny)) s después del borrado; pods ahora: $(k get pods -l app=ms-confiabilidad --no-headers | awk '{print $1}' | tr '\n' ' ')"
md "- RESTARTS de ms-confiabilidad: antes $reinicios_antes, después $(reinicios ms-confiabilidad); HPA con $(k get hpa ms-confiabilidad -o jsonpath='{.status.currentReplicas} réplicas y CPU al {.status.currentMetrics[0].resource.current.averageUtilization} %')"

ventana=$(( t_fin - t0 )); caida=$(( t_rep - t_iny ))
renovar_tokens
medida="$(awk -v n="$n_e3" -v f="$f_e3" 'BEGIN{ printf "%.6f", (n > 0) ? (n - f) / n : 0 }')"
# Disponibilidad media de UNA réplica en la ventana: una de N estuvo fuera "caida" segundos
a_replica="$(awk -v c="$caida" -v v="$ventana" -v r="$replicas_e3" 'BEGIN{ printf "%.6f", 1 - c / (r * v) }')"
paralelo() {  # réplicas → "porcentaje (fórmula)" que calcula ms-confiabilidad
  curl -s --max-time 10 -X POST "$BASE/api/v1/disponibilidad/paralelo" -H "Authorization: Bearer $TOKEN_OPERADOR" \
    -H 'Content-Type: application/json' -d "{\"disponibilidad\":$a_replica,\"replicas\":$1}" |
    awk '{ p = $0; f = $0; sub(/.*"porcentaje":"/, "", p); sub(/".*/, "", p); sub(/.*"formula":"/, "", f); sub(/".*/, "", f); print p " (" f ")" }'
}
md ""
md "**Disponibilidad medida frente a la calculada por el propio servicio.**"
md ""
md "- Medida por Locust en los ${ventana} s: $n_e3 peticiones, $f_e3 fallas → **$(awk -v m="$medida" 'BEGIN{printf "%.4f", m * 100}') %**."
md "- Una réplica estuvo fuera ${caida} s de ${ventana} s: disponibilidad media por réplica $a_replica."
md "- POST /api/v1/disponibilidad/paralelo con esa disponibilidad, cambiando solo el número de réplicas:"
md ""
md "| Réplicas | Calculada por ms-confiabilidad |"
md "|---:|---|"
for n in 1 2 "$replicas_e3" 6; do md "| $n | $(paralelo "$n") |"; done
md ""
md "- Lectura: con una sola réplica, los ${caida} s de reposición habrían sido caída completa; con $replicas_e3 en paralelo la"
md "  fórmula promete casi 100 % y la medición lo confirma si no hubo fallas. La fórmula supone fallas independientes"
md "  y conmutación instantánea: lo que no ve son las peticiones que estaban dentro del pod borrado."

if awk -v n="$n_e3" -v f="$f_e3" 'BEGIN{ exit !(n > 0 && (n - f) / n >= 0.995) }' && [ "$caida" -le 60 ] \
   && [ "$reinicios_antes" = "$(reinicios ms-confiabilidad)" ]; then
  md ""
  md "**Conclusión.** Hipótesis CONFIRMADA: ms-confiabilidad aguantó la pérdida de una réplica con carga, la repuso en"
  md "${caida} s sin reinicios y los escenarios guardados se siguieron leyendo desde cualquier réplica. Revise el p95 de"
  md "la fase \"durante\" frente a ${SLO_P95_MS} ms."
else
  md ""
  md "**Conclusión.** Hipótesis REFUTADA: éxito $(awk -v m="$medida" 'BEGIN{printf "%.3f", m * 100}') %, reposición de ${caida} s. Ver la observación."
fi
md ""
md "Informes de Locust: reportes/caos_e1.html, reportes/caos_e2.html, reportes/caos_e3.html y sus CSV con el historial por segundo."
echo
echo "Registro completo en $REGISTRO"
