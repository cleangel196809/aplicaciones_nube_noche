#!/usr/bin/env bash
# Las 12 verificaciones de integración del Parcial 3 (enunciado §10.4, 1,25 puntos cada una).
#
#   make cluster && make desplegar && make e2e      (o: bash scripts/e2e-k8s.sh)
#
# Solo usa bash, curl y kubectl (y docker para medir las imágenes y correr Locust): corre igual en
# Linux, en el flujo de CI y en Git Bash de Windows. Nada de `kubectl run` ni pods sueltos: se entra a
# los pods que ya existen con `kubectl exec`. Termina con código 1 si alguna verificación falla.
set -uo pipefail
NS="${NS:-mercadoandino}"
BASE="${BASE:-http://127.0.0.1:8080}"
CLUSTER="${CLUSTER:-andino}"
VERSION="${VERSION:-1.0.0}"
RAIZ="${RAIZ:-$(cd "$(dirname "$0")/.." && pwd)}"
SERVICIOS=(bff-web ms-catalogo ms-inventario ms-pedidos ms-pagos ms-confiabilidad)
SLO_P95_MS=300
TMP="$(mktemp -d)"
trap 'touch "$TMP/parar"; wait 2>/dev/null; rm -rf "$TMP"' EXIT

k() { kubectl -n "$NS" "$@"; }
token() { bash "$RAIZ/scripts/token.sh" "$1"; }
nota() { echo "    $*"; }
# curl que imprime "código tiempo_en_segundos" y deja el cuerpo en $TMP/cuerpo
pedir() { curl -s -o "$TMP/cuerpo" -w '%{http_code} %{time_total}' --max-time 10 "$@"; }
# python dentro de un pod que ya existe (las imágenes Alpine de los servicios traen Python)
en_pod() { k exec "deploy/$1" -c api -- python -c "$2"; }

# ---------- Carga de fondo: varios bucles de curl que anotan el código de cada respuesta ----------
# Un archivo por bucle: en Git Bash (Windows) dos procesos que agregan al mismo archivo se pisan líneas
CARGA_PIDS=()
iniciar_carga() {  # prefijo [args de curl...]
  local prefijo="$1" i; shift
  rm -f "$TMP/parar" "$prefijo".*
  for i in 1 2 3 4; do
    ( while [ ! -f "$TMP/parar" ]; do
        curl -s -o /dev/null -w '%{http_code}\n' --max-time 5 "$@" >> "$prefijo.$i"
      done ) &
    CARGA_PIDS+=("$!")
  done
}
detener_carga() { touch "$TMP/parar"; wait "${CARGA_PIDS[@]}" 2>/dev/null; CARGA_PIDS=(); }
contar() {  # prefijo → "total ok 5xx fallas_de_conexion"
  cat "$1".* 2>/dev/null | awk '{t++} /^2/{o++} /^5/{e++} /^000/{c++} END{printf "%d %d %d %d", t, o, e, c}'
}

# ---------- Marcador ----------
APROBADAS=0
RESULTADOS=()
verificar() {  # número nombre función
  echo; echo "[$1] $2"
  if "$3"; then
    APROBADAS=$((APROBADAS + 1)); RESULTADOS+=("  ✔ $1. $2"); echo "  ✔ APROBADA"
  else
    RESULTADOS+=("  ✘ $1. $2"); echo "  ✘ FALLIDA"
  fi
}

# 1 ─ make cluster && make desplegar dejó todo arriba, sin pasos manuales
c1_arranque() {
  k wait --for=condition=Available deploy --all --timeout=180s >/dev/null || return 1
  k rollout status statefulset/confiabilidad-bd --timeout=120s >/dev/null || return 1
  local mal
  mal="$(k get pods --no-headers | awk '$3 != "Running" {print $1" "$3}')"
  [ -z "$mal" ] || { nota "pods sin Running: $mal"; return 1; }
  local r; r="$(pedir "$BASE/bff/v1/catalogo")"
  nota "todos los Deployment Available; el perímetro responde GET /bff/v1/catalogo → ${r%% *}"
  [ "${r%% *}" = 200 ]
}

# 2 ─ READY 3/3 en cada microservicio (con HPA pueden ser más, pero todas listas y nunca menos de 3)
c2_replicas() {
  local ok=0 svc listas hpa
  for svc in "${SERVICIOS[@]}"; do
    listas="$(k get deploy "$svc" -o jsonpath='{.status.readyReplicas}/{.spec.replicas}')"
    hpa="$(k get hpa "$svc" -o jsonpath=' (HPA {.spec.minReplicas}-{.spec.maxReplicas})' 2>/dev/null)"
    nota "$svc $listas$hpa"
    awk -F/ -v l="$listas" 'BEGIN{ split(l, p, "/"); exit !(p[1] == p[2] && p[1] >= 3) }' || ok=1
  done
  return $ok
}

# 3 ─ cada imagen pesa menos de 250 MB y corre con uid 10001
c3_imagenes() {
  local ok=0 svc img bytes uid
  for svc in "${SERVICIOS[@]}"; do
    img="$(k get deploy "$svc" -o jsonpath='{.spec.template.spec.containers[0].image}')"
    bytes="$(docker image inspect -f '{{.Size}}' "$img" 2>/dev/null || echo 0)"
    uid="$(k exec "deploy/$svc" -c api -- id -u 2>/dev/null | tr -d '\r')"
    nota "$img  $((bytes / 1000000)) MB  uid=$uid"
    [[ "$img" == *:latest || "$img" != *:* ]] && { nota "etiqueta prohibida en $img"; ok=1; }
    { [ "$bytes" -gt 0 ] && [ "$bytes" -lt 250000000 ] && [ "$uid" = 10001 ]; } || ok=1
  done
  return $ok
}

# 4 ─ un pod resuelve otro servicio por su nombre (DNS interno en lugar del registro)
c4_dns() {
  local ip esperada
  ip="$(en_pod ms-pedidos "import socket; print(socket.gethostbyname('ms-inventario'))" | tr -d '\r')"
  esperada="$(k get svc ms-inventario -o jsonpath='{.spec.clusterIP}')"
  nota "desde ms-pedidos: ms-inventario → $ip (ClusterIP del Service: $esperada)"
  [ -n "$ip" ] && [ "$ip" = "$esperada" ]
}

# 5 ─ compra por el perímetro con el token de ana.cliente: 201 CONFIRMADO
TRAZA=""
c5_compra() {
  local tk r
  tk="$(token cliente)" || return 1
  # traceparent propio: así sabemos qué traza buscar en Tempo (verificación 12)
  TRAZA="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
  r="$(pedir -X POST "$BASE/bff/v1/compras" -H "Authorization: Bearer $tk" -H 'Content-Type: application/json' \
       -H "Idempotency-Key: e2e-$TRAZA" -H "traceparent: 00-$TRAZA-$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')-01" \
       -d '{"sku":"CAF-001","unidades":1,"medio_pago":"tarjeta"}')"
  nota "POST /bff/v1/compras → $r  $(cat "$TMP/cuerpo")"
  [ "${r%% *}" = 201 ] && grep -q '"estado":"CONFIRMADO"' "$TMP/cuerpo"
}

# 6 ─ 401 con WWW-Authenticate sin token; 403 con un token válido sin el ámbito
c6_seguridad() {
  local cabeceras codigo tk r
  cabeceras="$(curl -s -D - -o /dev/null -X POST "$BASE/bff/v1/compras" -H 'Content-Type: application/json' \
              -d '{"sku":"CAF-001","unidades":1,"medio_pago":"tarjeta"}')"
  codigo="$(printf '%s' "$cabeceras" | head -1 | awk '{print $2}')"
  nota "sin token → $codigo  $(printf '%s' "$cabeceras" | grep -i '^www-authenticate' | tr -d '\r')"
  tk="$(token sin-ambito)" || return 1
  r="$(pedir -X POST "$BASE/bff/v1/compras" -H "Authorization: Bearer $tk" -H 'Content-Type: application/json' \
       -d '{"sku":"CAF-001","unidades":1,"medio_pago":"tarjeta"}')"
  nota "token de pablo.sinambito → ${r%% *}  $(cat "$TMP/cuerpo")"
  [ "$codigo" = 401 ] && printf '%s' "$cabeceras" | grep -qi '^www-authenticate: Bearer' && [ "${r%% *}" = 403 ]
}

# Carga para 7 y 8: cálculo de ms-confiabilidad por el perímetro (toca el servicio que se actualiza)
CUERPO_SERIE='{"servicios":[{"nombre":"bff-web","disponibilidad":0.999},{"nombre":"ms-pedidos","disponibilidad":0.995}]}'
carga_confiabilidad() {
  iniciar_carga "$1" -X POST "$BASE/api/v1/disponibilidad/serie" -H "Authorization: Bearer $TOKEN_OPERADOR" \
    -H 'Content-Type: application/json' -d "$CUERPO_SERIE"
}

# 7 ─ set image con carga activa: cero 5xx y rollout status exitoso
c7_actualizacion() {
  TOKEN_OPERADOR="$(token operador)" || return 1
  local nueva="mercadoandino/ms-confiabilidad:1.0.1"
  # 1.0.1 = otra etiqueta de la misma construcción: lo que se prueba es el mecanismo de actualización
  docker tag "mercadoandino/ms-confiabilidad:$VERSION" "$nueva" && kind load docker-image "$nueva" --name "$CLUSTER" >/dev/null 2>&1
  carga_confiabilidad "$TMP/c7"; sleep 3
  k set image deploy/ms-confiabilidad "api=$nueva" >/dev/null
  local estado=0
  k rollout status deploy/ms-confiabilidad --timeout=240s >/dev/null || estado=1
  sleep 3; detener_carga
  read -r total ok e5 conexion <<< "$(contar "$TMP/c7")"
  nota "set image → $nueva; rollout status: $([ $estado = 0 ] && echo exitoso || echo FALLÓ)"
  nota "respuestas durante la actualización: $total (2xx=$ok, 5xx=$e5, sin conexión=$conexion)"
  [ $estado = 0 ] && [ "$total" -gt 20 ] && [ "$e5" = 0 ] && [ "$conexion" = 0 ]
}

# 8 ─ rollout undo vuelve a la versión anterior sin errores
c8_reversion() {
  carga_confiabilidad "$TMP/c8"; sleep 2
  # (kubectl avisa que undo no actualiza la anotación de apply: se guarda y solo se muestra si falla)
  k rollout undo deploy/ms-confiabilidad >/dev/null 2>"$TMP/undo" || { cat "$TMP/undo"; return 1; }
  local estado=0 img
  k rollout status deploy/ms-confiabilidad --timeout=240s >/dev/null || estado=1
  sleep 3; detener_carga
  img="$(k get deploy ms-confiabilidad -o jsonpath='{.spec.template.spec.containers[0].image}')"
  read -r total ok e5 conexion <<< "$(contar "$TMP/c8")"
  nota "rollout undo → imagen $img; respuestas: $total (2xx=$ok, 5xx=$e5, sin conexión=$conexion)"
  [ $estado = 0 ] && [ "$img" = "mercadoandino/ms-confiabilidad:$VERSION" ] && [ "$e5" = 0 ] && [ "$conexion" = 0 ]
}

# 9 ─ kubectl delete pod con carga: el servicio sigue respondiendo y el pod se reprograma
c9_caida_replica() {
  local victima nuevos
  victima="$(k get pods -l app=bff-web -o jsonpath='{.items[0].metadata.name}')"
  iniciar_carga "$TMP/c9" "$BASE/bff/v1/fichas/CAF-001"; sleep 3
  k delete pod "$victima" --wait=false >/dev/null
  sleep 2
  k rollout status deploy/bff-web --timeout=120s >/dev/null
  k wait --for=delete "pod/$victima" --timeout=60s >/dev/null 2>&1
  sleep 2; detener_carga
  nuevos="$(k get deploy bff-web -o jsonpath='{.status.readyReplicas}')"
  read -r total ok e5 conexion <<< "$(contar "$TMP/c9")"
  nota "borrado $victima con carga; respuestas: $total (2xx=$ok, 5xx=$e5, sin conexión=$conexion)"
  nota "bff-web vuelve a $nuevos/3 listas con un pod nuevo: $(k get pods -l app=bff-web --no-headers | awk '{print $1}' | tr '\n' ' ')"
  [ "$nuevos" = 3 ] && [ "$e5" = 0 ] && [ "$conexion" = 0 ] && [ "$ok" -gt 20 ]
}

# 10 ─ ms-inventario en 0 réplicas: pedidos responde 503 en menos de 1 s y el circuito se abre
c10_dependencia() {
  local tk r codigo tiempo peor=0 todos503=0 abierto=1 i
  tk="$(token cliente)" || return 1
  k scale deploy/ms-inventario --replicas=0 >/dev/null
  k wait --for=delete pod -l app=ms-inventario --timeout=90s >/dev/null 2>&1
  # Estado estable "0 réplicas": el Service ya no tiene endpoints y kube-proxy ya rechaza la conexión.
  # (En el instante en que desaparecen los pods, una conexión nueva puede perderse y esperar el timeout
  # de conexión de 2 s; esa transición la mide el experimento de caos, no esta verificación.)
  local inicio=$SECONDS
  until [ -z "$(k get endpointslices -l kubernetes.io/service-name=ms-inventario \
                 -o jsonpath='{.items[*].endpoints[*].addresses[*]}')" ] || [ $((SECONDS - inicio)) -gt 30 ]; do
    sleep 1
  done
  sleep 2
  for i in $(seq 1 12); do
    r="$(pedir -X POST "$BASE/api/v1/pedidos" -H "Authorization: Bearer $tk" -H 'Content-Type: application/json' \
         -d '{"sku":"CAF-001","unidades":1,"medio_pago":"tarjeta"}')"
    codigo="${r%% *}"; tiempo="${r##* }"
    [ "$codigo" = 503 ] || todos503=1
    grep -q '"circuito":"abierto"' "$TMP/cuerpo" && abierto=0
    peor="$(awk -v a="$peor" -v b="$tiempo" 'BEGIN{print (b > a) ? b : a}')"
    [ "$i" -le 2 ] || [ "$i" -ge 11 ] && nota "pedido $i → $codigo en ${tiempo}s  $(cat "$TMP/cuerpo")"
  done
  nota "la respuesta más lenta tardó ${peor}s"
  for pod in $(k get pods -l app=ms-pedidos -o jsonpath='{.items[*].metadata.name}'); do
    nota "$pod: $(k exec "$pod" -c api -- python -c "import urllib.request as u; print(u.urlopen('http://127.0.0.1:8003/diagnostico').read().decode())" | grep -o '"ms-inventario":"[a-z-]*"')"
  done
  # Recuperación: vuelve inventario y, pasado el periodo del circuito, la compra vuelve a 201
  k scale deploy/ms-inventario --replicas=3 >/dev/null
  k rollout status deploy/ms-inventario --timeout=180s >/dev/null
  local recupera=1 inicio=$SECONDS
  while [ $((SECONDS - inicio)) -lt 60 ]; do
    r="$(pedir -X POST "$BASE/api/v1/pedidos" -H "Authorization: Bearer $tk" -H 'Content-Type: application/json' \
         -d '{"sku":"CAF-001","unidades":1,"medio_pago":"tarjeta"}')"
    [ "${r%% *}" = 201 ] && { recupera=0; break; }
    sleep 2
  done
  nota "inventario de vuelta: la compra responde 201 tras $((SECONDS - inicio)) s"
  [ $todos503 = 0 ] && [ $abierto = 0 ] && awk -v p="$peor" 'BEGIN{exit !(p < 1.0)}' && [ $recupera = 0 ]
}

# 11 ─ base caída: pods NotReady y RESTARTS sin cambios (liveness no toca la base)
reinicios() { k get pods -l app=ms-confiabilidad -o jsonpath='{range .items[*]}{.status.containerStatuses[0].restartCount}{"\n"}{end}' | awk '{s+=$1} END{print s+0}'; }
c11_readiness() {
  local antes despues listas=3 inicio
  antes="$(reinicios)"
  k scale statefulset/confiabilidad-bd --replicas=0 >/dev/null
  inicio=$SECONDS
  while [ $((SECONDS - inicio)) -lt 90 ]; do
    listas="$(k get deploy ms-confiabilidad -o jsonpath='{.status.readyReplicas}')"; listas="${listas:-0}"
    [ "$listas" = 0 ] && break
    sleep 2
  done
  nota "base apagada: ms-confiabilidad con $listas pods listos tras $((SECONDS - inicio)) s"
  k get pods -l app=ms-confiabilidad --no-headers | sed 's/^/      /'
  sleep 20  # tiempo de sobra para que liveness fallara si tocara la base
  despues="$(reinicios)"
  nota "RESTARTS antes=$antes después=$despues (20 s más con la base caída)"
  k scale statefulset/confiabilidad-bd --replicas=1 >/dev/null
  k rollout status statefulset/confiabilidad-bd --timeout=120s >/dev/null
  inicio=$SECONDS
  # el HPA (mín. 3, máx. 6) pudo subir réplicas con la carga de 7 y 8: se compara contra las deseadas
  completas() { k get deploy ms-confiabilidad -o jsonpath='{.status.readyReplicas}/{.spec.replicas}' | awk -F/ '$1 == $2 && $1 >= 3'; }
  until [ -n "$(completas)" ] || [ $((SECONDS - inicio)) -gt 120 ]; do sleep 2; done
  nota "base de vuelta: ms-confiabilidad $(k get deploy ms-confiabilidad -o jsonpath='{.status.readyReplicas}/{.spec.replicas}') listas en $((SECONDS - inicio)) s"
  [ "$listas" = 0 ] && [ "$antes" = "$despues" ] && [ -n "$(completas)" ]
}

# 12 ─ una traza con tres o más servicios en Tempo; p95 de la carga dentro del SLO
c12_traza_slo() {
  local servicios="" inicio=$SECONDS consulta
  consulta="
import json, urllib.request as u
datos = json.load(u.urlopen('http://tempo:3200/api/traces/$TRAZA'))
vistos = set()
def recorrer(x):
    if isinstance(x, dict):
        if x.get('key') == 'service.name':
            vistos.add(x['value'].get('stringValue'))
        for v in x.values(): recorrer(v)
    elif isinstance(x, list):
        for v in x: recorrer(v)
recorrer(datos)
print(' '.join(sorted(vistos)))"
  while [ -n "$TRAZA" ] && [ $((SECONDS - inicio)) -lt 60 ]; do
    servicios="$(en_pod ms-pedidos "$consulta" 2>/dev/null | tr -d '\r')"
    [ "$(wc -w <<< "$servicios")" -ge 3 ] && break
    sleep 5
  done
  nota "traza $TRAZA en Tempo: $servicios"
  # p95 con carga: Locust DENTRO de la red de kind (50 compradores, 30 s) entrando por el perímetro.
  # Medir con curl desde Windows sumaba el reenvío de puertos de Docker Desktop, que no es del sistema.
  local carga=0
  ESTRICTO=1 SLO_P95_MS="$SLO_P95_MS" bash "$RAIZ/scripts/carga.sh" 50 30s e2e_carga Comprador > "$TMP/carga" 2>&1 || carga=1
  sed 's/^/    /' "$TMP/carga"
  [ "$(wc -w <<< "$servicios")" -ge 3 ] && [ $carga = 0 ]
}

echo "MercadoAndino · verificaciones de integración en Kubernetes ($(date '+%Y-%m-%d %H:%M:%S'))"
echo "Contexto: $(kubectl config current-context) · namespace $NS · perímetro $BASE"
verificar 1 "Clúster y arranque" c1_arranque
verificar 2 "Tres réplicas listas" c2_replicas
verificar 3 "Imágenes < 250 MB y uid 10001" c3_imagenes
verificar 4 "DNS interno" c4_dns
verificar 5 "Compra por el perímetro" c5_compra
verificar 6 "Sin token y ámbito insuficiente" c6_seguridad
verificar 7 "Actualización progresiva con carga" c7_actualizacion
verificar 8 "Reversión" c8_reversion
verificar 9 "Caída de una réplica con carga" c9_caida_replica
verificar 10 "Caída de una dependencia" c10_dependencia
verificar 11 "Readiness sin reinicios" c11_readiness
verificar 12 "Traza y SLO" c12_traza_slo

echo; echo "Resumen"; printf '%s\n' "${RESULTADOS[@]}"
echo "Aprobadas: $APROBADAS/12 → $(awk -v a="$APROBADAS" 'BEGIN{printf "%.2f", a * 1.25}') de 15 puntos"
[ "$APROBADAS" = 12 ]
