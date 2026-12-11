#!/usr/bin/env bash
# Evidencias del Proyecto final de ms-pagos en kind. Cada paso guarda su salida REAL
# en evidencias/NN-*.txt. Requiere el clúster ya desplegado (make cluster desplegar)
# y la imagen 1.0.1 cargada (make imagen VERSION=1.0.1 && kind load ...).
#
#   bash scripts/evidencias-k8s.sh
set -uo pipefail
NS=${NS:-mercadoandino}
DIR=${DIR:-evidencias}
USUARIOS=${USUARIOS:-50}
DURACION_SLO=${DURACION_SLO:-3m}
mkdir -p "$DIR"
k() { kubectl -n "$NS" "$@"; }
titulo() { printf '\n$ %s\n' "$*"; }
corre() { titulo "$*"; "$@" 2>&1; }

# Lanza el Job de Locust con otro nombre, usuarios y duración.
carga() {
  local nombre=$1 usuarios=$2 duracion=$3
  k delete job "$nombre" --ignore-not-found --wait=true >/dev/null 2>&1
  sed -e "s/name: carga-pagos/name: $nombre/" \
      -e "s/value: \"50\"/value: \"$usuarios\"/" \
      -e "s/value: \"3m\"/value: \"$duracion\"/" k8s/pruebas/carga-job.yaml | k apply -f - >/dev/null
}
fin_carga() {
  local nombre=$1
  k wait --for=condition=complete "job/$nombre" --timeout=600s >/dev/null 2>&1 \
    || k wait --for=condition=failed "job/$nombre" --timeout=5s >/dev/null 2>&1
  k logs "job/$nombre" --tail=-1
}
# Resume el CSV de Locust: peticiones, fallos, 5xx y percentiles del agregado.
resumen() {
  python3 - "$1" <<'PY'
import csv, io, re, sys
texto = open(sys.argv[1], encoding="utf-8").read()
partes = texto.split("=== resultado_failures.csv ===")
stats = partes[0].split("=== resultado_stats.csv ===")[-1].strip()
fallos = partes[1].strip() if len(partes) > 1 else ""
filas = list(csv.DictReader(io.StringIO(stats)))
total = next((f for f in filas if f["Name"] == "Aggregated"), None)
cinco = 0
for f in csv.DictReader(io.StringIO(fallos)):
    if re.search(r"\b5\d\d\b", f.get("Error", "")):
        cinco += int(f.get("Occurrences", 0))
for f in filas:
    print(f"{f['Name']:<36} n={f['Request Count']:>6} fallos={f['Failure Count']:>4} "
          f"p50={f['50%']:>5} ms p95={f['95%']:>5} ms p99={f['99%']:>5} ms")
if total:
    print(f"\nTOTAL peticiones={total['Request Count']} fallos={total['Failure Count']} "
          f"respuestas_5xx={cinco} p50={total['50%']} ms p95={total['95%']} ms p99={total['99%']} ms")
    print("SLO de latencia (p95 < 300 ms):", "CUMPLE" if float(total["95%"]) < 300 else "NO CUMPLE")
PY
}

# ---------------------------------------------------------------- 00 entorno
{
  corre kind version
  corre kubectl version
  corre docker version --format '{{.Server.Version}}'
  corre k get nodes -o wide
} > "$DIR/00-entorno.txt"

# ---------------------------------------------------------------- 01 imagen (F1)
{
  corre docker image ls mercadoandino/ms-pagos
  corre docker run --rm --entrypoint id mercadoandino/ms-pagos:1.0.0 -u
  corre docker inspect mercadoandino/ms-pagos:1.0.0 --format 'User={{.Config.User}} Cmd={{json .Config.Cmd}} Healthcheck={{json .Config.Healthcheck.Test}}'
  corre docker history --format '{{.Size}}\t{{.CreatedBy}}' mercadoandino/ms-pagos:1.0.0
  titulo "docker history --no-trunc ... | grep -iE 'password|secret|token|PAGOS_URL_BD'"
  if docker history --no-trunc mercadoandino/ms-pagos:1.0.0 | grep -iE 'password|secret|token|PAGOS_URL_BD'; then
    echo "ATENCIÓN: posible secreto en las capas"
  else
    echo "(sin coincidencias: no hay secretos en las capas)"
  fi
} > "$DIR/01-imagen.txt"

# ---------------------------------------------------------------- 02 despliegue (F2)
{
  corre k get deploy,statefulset,pods,svc,pdb -o wide
  corre k get endpoints ms-pagos
  titulo "sondas declaradas"
  k get deploy ms-pagos -o jsonpath='{range .spec.template.spec.containers[0]}startup={.startupProbe.httpGet.path} liveness={.livenessProbe.httpGet.path} readiness={.readinessProbe.httpGet.path}{"\n"}requests={.resources.requests} limits={.resources.limits}{"\n"}{end}'
  k get deploy ms-pagos -o jsonpath='terminationGracePeriodSeconds={.spec.template.spec.terminationGracePeriodSeconds} strategy={.spec.strategy}{"\n"}'
  titulo "DNS interno: un pod resuelve ms-pagos y ms-inventario por nombre"
  k exec deploy/emisor-pruebas -- python -c "import socket;[print(n, '->', socket.gethostbyname(n)) for n in ('ms-pagos','ms-inventario','pagos-db')]"
} > "$DIR/02-despliegue.txt"

# ---------------------------------------------------------------- 03 seguridad dentro del clúster
k exec -i deploy/emisor-pruebas -- python - > "$DIR/03-seguridad.txt" 2>&1 <<'PY'
import httpx
url = "http://ms-pagos/api/v1/autorizaciones"
cuerpo = {"sku": "CAF-001", "unidades": 1, "medio_pago": "tarjeta"}
def token(ambitos, sub):
    return httpx.post("http://emisor-pruebas/token", params={"ambitos": ambitos, "sub": sub}).json()["access_token"]
def ver(nombre, r):
    print(f"{nombre}: HTTP {r.status_code} · WWW-Authenticate={r.headers.get('www-authenticate')} · {r.text[:160]}")
ver("Sin token", httpx.post(url, json=cuerpo))
ver("Token solo pagos:leer", httpx.post(url, json=cuerpo, headers={"Authorization": "Bearer " + token("pagos:leer", "luis.auditor")}))
r = httpx.post(url, json=cuerpo, headers={"Authorization": "Bearer " + token("pagos:autorizar pagos:leer", "ana.cliente")})
ver("Token de ana.cliente con pagos:autorizar", r)
print("\nEl 201 prueba que ms-pagos propagó el token a ms-inventario: el simulador de")
print("inventario responde 401 a cualquier petición sin Authorization.")
pid = r.json()["autorizacion_id"]
ev = httpx.get(f"{url}/{pid}/eventos", headers={"Authorization": "Bearer " + token("pagos:leer", "luis.auditor")})
ver("Eventos (sub del token)", ev)
PY

# ---------------------------------------------------------------- 04 rollout y undo con carga (F2)
carga carga-rollout 30 150s
sleep 25
{
  corre k rollout history deploy/ms-pagos
  titulo "kubectl set image deploy/ms-pagos api=mercadoandino/ms-pagos:1.0.1   (con la carga activa)"
  inicio=$(date +%s)
  k set image deploy/ms-pagos api=mercadoandino/ms-pagos:1.0.1 2>&1
  corre k rollout status deploy/ms-pagos --timeout=240s
  echo "duración del rollout: $(( $(date +%s) - inicio )) s"
  corre k get pods -l app=ms-pagos -o custom-columns=POD:.metadata.name,IMAGEN:.spec.containers[0].image,LISTO:.status.containerStatuses[0].ready,REINICIOS:.status.containerStatuses[0].restartCount
  sleep 10
  titulo "kubectl rollout undo deploy/ms-pagos   (con la carga activa)"
  inicio=$(date +%s)
  k rollout undo deploy/ms-pagos 2>&1
  corre k rollout status deploy/ms-pagos --timeout=240s
  echo "duración de la reversión: $(( $(date +%s) - inicio )) s"
  corre k rollout history deploy/ms-pagos
  corre k get deploy ms-pagos -o jsonpath='{.spec.template.spec.containers[0].image}{"\n"}'
} > "$DIR/04-rollout-undo.txt"
fin_carga carga-rollout > "$DIR/04-carga-durante-rollout.log"
{ echo "Carga de Locust durante set image + rollout undo (30 usuarios, 150 s):"; resumen "$DIR/04-carga-durante-rollout.log"; } >> "$DIR/04-rollout-undo.txt"

# ---------------------------------------------------------------- 05 caos: kubectl delete pod con carga (F5)
carga carga-caos 30 90s
sleep 25
{
  echo "HIPÓTESIS: si se elimina 1 de las 3 réplicas de ms-pagos con carga activa, el Service"
  echo "deja de enviarle tráfico, no aparecen respuestas 5xx y Kubernetes la reemplaza en < 30 s."
  echo "ALCANCE: un pod de ms-pagos; namespace $NS. INYECCIÓN: kubectl delete pod --wait=false."
  corre k get pods -l app=ms-pagos -o wide
  victima=$(k get pods -l app=ms-pagos -o jsonpath='{.items[0].metadata.name}')
  inicio=$(date +%s)
  titulo "kubectl delete pod $victima --wait=false"
  k delete pod "$victima" --wait=false 2>&1
  sleep 2
  until [ "$(k get deploy ms-pagos -o jsonpath='{.status.readyReplicas}')" = "3" ] \
        && ! k get pod "$victima" >/dev/null 2>&1; do sleep 1; done
  echo "OBSERVACIÓN: 3/3 réplicas listas de nuevo a los $(( $(date +%s) - inicio )) s"
  corre k get pods -l app=ms-pagos -o wide
  corre k get events --field-selector involvedObject.kind=Pod --sort-by=.lastTimestamp
} > "$DIR/05-caos.txt" 2>&1
fin_carga carga-caos > "$DIR/05-carga-durante-caos.log"
{ echo; echo "Carga de Locust durante el experimento (30 usuarios, 90 s):"; resumen "$DIR/05-carga-durante-caos.log"; } >> "$DIR/05-caos.txt"

# ---------------------------------------------------------------- 06 Locust contra el SLO (F5)
carga carga-slo "$USUARIOS" "$DURACION_SLO"
fin_carga carga-slo > "$DIR/06-locust.log"
{ echo "Locust: $USUARIOS usuarios durante $DURACION_SLO, dentro del clúster, a través del Service ms-pagos"; resumen "$DIR/06-locust.log"; } > "$DIR/06-locust-resumen.txt"

# SLI medido desde las métricas que recolecta Prometheus (/metrics de cada réplica):
# fracción de autorizaciones bajo 0,3 s y fracción sin 5xx, sumando las 3 réplicas.
{
  echo "SLI calculado con la misma fórmula de las consultas PromQL de docs/SLO.md,"
  echo "sumando el /metrics de las 3 réplicas tras todas las cargas anteriores."
  for pod in $(k get pods -l app=ms-pagos -o jsonpath='{.items[*].metadata.name}'); do
    k exec "$pod" -- python -c "import urllib.request as r;print(r.urlopen('http://127.0.0.1:8004/metrics').read().decode())"
  done | python3 -c '
import re, sys
bajo = total = ok = peticiones = 0.0
for linea in sys.stdin:
    if linea.startswith("pagos_autorizacion_duracion_segundos_bucket") and "le=\"0.3\"" in linea:
        bajo += float(linea.split()[-1])
    elif linea.startswith("pagos_autorizacion_duracion_segundos_count"):
        total += float(linea.split()[-1])
    elif linea.startswith("http_server_request_duration_seconds_count") and "/api/v1/autorizaciones" in linea:
        n = float(linea.split()[-1]); peticiones += n
        if not re.search(r"http_response_status_code=\"5\d\d\"", linea): ok += n
print(f"autorizaciones medidas: {total:.0f}")
if total: print(f"SLI latencia  = {bajo:.0f}/{total:.0f} = {100*bajo/total:.3f} % bajo 300 ms (objetivo 95 %)")
if peticiones: print(f"SLI disponib. = {ok:.0f}/{peticiones:.0f} = {100*ok/peticiones:.3f} % sin 5xx (objetivo 99,8 %)")
print("Nota: incluye la carga del rollout/undo, la del caos y la de Locust.")
'
} > "$DIR/06-sli-metricas.txt" 2>&1

# ---------------------------------------------------------------- 07 circuito por dependencia (F5)
{
  pod=$(k get pods -l app=ms-pagos -o jsonpath='{.items[0].metadata.name}')
  ip=$(k get pod "$pod" -o jsonpath='{.status.podIP}')
  echo "Cada réplica tiene su propio circuito: se mide el pod $pod ($ip)."
  corre k scale deploy/ms-inventario --replicas=0
  k wait --for=delete pod -l app=ms-inventario --timeout=60s >/dev/null 2>&1
  corre k exec deploy/emisor-pruebas -- python /pruebas/sonda_circuito.py --url "http://$ip:8004" --intentos 8
  corre k scale deploy/ms-inventario --replicas=1
  k rollout status deploy/ms-inventario --timeout=120s >/dev/null
  echo "Se espera PAGOS_BREAKER_RESET_SEGUNDOS (15 s) para que el circuito pase a semiabierto..."
  sleep 16
  corre k exec deploy/emisor-pruebas -- python /pruebas/sonda_circuito.py --url "http://$ip:8004" --intentos 2
} > "$DIR/07-circuito.txt" 2>&1

# ---------------------------------------------------------------- 08 readiness sin reinicios
{
  echo "Base caída: los pods deben quedar NotReady (fuera del Service) SIN reiniciarse,"
  echo "porque liveness no consulta la base."
  corre k get pods -l app=ms-pagos -o custom-columns=POD:.metadata.name,LISTO:.status.containerStatuses[0].ready,REINICIOS:.status.containerStatuses[0].restartCount
  corre k scale statefulset/pagos-db --replicas=0
  sleep 30
  corre k get pods -l app=ms-pagos -o custom-columns=POD:.metadata.name,LISTO:.status.containerStatuses[0].ready,REINICIOS:.status.containerStatuses[0].restartCount
  corre k get endpoints ms-pagos
  corre k scale statefulset/pagos-db --replicas=1
  k rollout status statefulset/pagos-db --timeout=180s >/dev/null
  k wait --for=condition=available deploy/ms-pagos --timeout=120s >/dev/null
  sleep 10
  corre k get pods -l app=ms-pagos -o custom-columns=POD:.metadata.name,LISTO:.status.containerStatuses[0].ready,REINICIOS:.status.containerStatuses[0].restartCount
} > "$DIR/08-readiness.txt" 2>&1

echo "Evidencias en $DIR/:"; ls -1 "$DIR"
