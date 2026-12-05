#!/usr/bin/env bash
# Reglas automaticas del Parcial 2 · Corte 2 (semanas 1 a 7). Complementa a verificar_estructura.sh.
#
# Uso:
#   scripts/verificar_parcial2.sh              # informa; solo falla por incumplimientos en lo ya iniciado
#   scripts/verificar_parcial2.sh --estricto   # ademas falla por lo pendiente (uselo antes de entregar)
#
# Codigo de salida: 0 = sin errores, 1 = hay errores.
set -u
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"; cd "$RAIZ" || exit 2
ESTRICTO=0; [ "${1:-}" = "--estricto" ] && ESTRICTO=1

SERVICIOS="ms-catalogo ms-inventario ms-pagos ms-pedidos bff-web ms-confiabilidad"
CON_BD="ms-catalogo ms-inventario ms-pagos ms-pedidos ms-confiabilidad"      # bff-web no tiene base
errores=0; pendientes=0
ok()   { echo "  [OK]    $*"; }
mal()  { echo "  [ERROR] $*"; errores=$((errores + 1)); }
pend() { echo "  [PEND]  $*"; pendientes=$((pendientes + 1)); }
tiene() { grep -rIqE --include='*.py' "$1" "$2" 2>/dev/null; }

echo "== Reglas globales del Parcial 2 =="
# 1. Ningun JWT ni secreto de Keycloak escrito en archivos versionados.
jwt="$(git grep -I -n -E 'eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}' -- ':!docs' ':!*.md' ':!tests' 2>/dev/null || true)"
[ -n "$jwt" ] && { mal "Hay un JWT escrito en el repositorio (rote el cliente y retirelo del historial):"; echo "$jwt" | head -5 | sed 's/^/           /'; } || ok "Sin tokens escritos en el codigo"
sec="$(git grep -I -n -i -E 'client_secret[[:space:]]*[:=][[:space:]]*["'\'']?[A-Za-z0-9]{8,}' -- ':!docs' ':!*.md' ':!*.example' ':!scripts/token.sh' 2>/dev/null || true)"
[ -n "$sec" ] && { mal "client_secret escrito en el repositorio:"; echo "$sec" | head -5 | sed 's/^/           /'; } || ok "Sin client_secret versionado"
# 2. Inseguridades prohibidas por la semana 7.
bad="$(grep -rIn --include='*.py' -E 'verify_signature["'\'']?[[:space:]]*[:=][[:space:]]*False|X-Usuario' servicios plataforma 2>/dev/null || true)"
[ -n "$bad" ] && { mal "Validacion de token desactivada o cabecera de identidad confiada:"; echo "$bad" | head -5 | sed 's/^/           /'; } || ok "Sin verify_signature=False ni X-Usuario"
# 3. print() como diagnostico (prohibido en la semana 6).
pr="$(grep -rIn --include='*.py' -E '^[[:space:]]*print\(' servicios/*/app plataforma 2>/dev/null || true)"
[ -n "$pr" ] && { mal "print() en el codigo de la aplicacion (use structlog):"; echo "$pr" | head -5 | sed 's/^/           /'; } || ok "Sin print() en app/"

echo; echo "== Servicios: capas del Parcial 2 =="
for s in $SERVICIOS; do
  d="servicios/$s"; echo "- $s"
  if [ ! -f "$d/pyproject.toml" ]; then pend "Servicio aun no iniciado"; continue; fi
  # Seguridad (semana 7)
  if [ -f "$d/app/seguridad.py" ] && [ -f "$d/app/dependencias.py" ]; then
    ok "seguridad.py y dependencias.py"
    grep -q 'algorithms=\["RS256"\]' "$d/app/seguridad.py" && ok "algoritmo fijado a RS256" || mal "seguridad.py debe fijar algorithms=[\"RS256\"]"
    grep -q 'requiere_ambito' "$d/app/dependencias.py" && ok "fabrica requiere_ambito" || mal "Falta la fabrica requiere_ambito"
  else
    pend "Falta app/seguridad.py y app/dependencias.py (semana 7)"
  fi
  # Observabilidad (semana 6)
  if [ -f "$d/app/observabilidad.py" ]; then
    ok "observabilidad.py"
    tiene 'BatchSpanProcessor' "$d/app" && ok "BatchSpanProcessor (exportacion no bloqueante)" || mal "Use BatchSpanProcessor, no exportacion sincrona"
    tiene 'merge_contextvars' "$d/app" && ok "structlog con merge_contextvars" || mal "structlog debe incluir merge_contextvars"
  else
    pend "Falta app/observabilidad.py (semana 6)"
  fi
  # Resiliencia (semana 5) y salud
  tiene 'health/ready' "$d/app" && ok "/health/ready" || pend "Falta /health/ready (readiness que revisa la base)"
  tiene 'health/live'  "$d/app" && ok "/health/live"  || pend "Falta /health/live"
  case "$s" in
    ms-pagos|ms-pedidos|bff-web)
      tiene 'pybreaker' "$d/app" && ok "cortocircuito (pybreaker)" || pend "Falta el cortocircuito por dependencia"
      tiene 'tenacity'  "$d/app" && ok "reintento (tenacity)"      || pend "Falta el reintento con jitter" ;;
    *) tiene 'Semaphore' "$d/app" && ok "mamparo (Semaphore)" || pend "Falta el mamparo en las escrituras" ;;
  esac
  # Persistencia (semana 2)
  if echo " $CON_BD " | grep -q " $s "; then
    ls "$d"/app/repositorios/sql*.py >/dev/null 2>&1 && ok "repositorio SQL" || pend "Falta app/repositorios/sql.py"
  fi
  # Capas y prohibiciones heredadas del Parcial 1
  if [ -d "$d/app/servicios" ]; then
    uso="$(grep -rIn --include='*.py' -iE '^[[:space:]]*(from|import)[[:space:]]+(fastapi|starlette)' "$d/app/servicios" || true)"
    [ -n "$uso" ] && { mal "servicios/ importa FastAPI:"; echo "$uso" | sed 's/^/           /'; } || ok "app/servicios sin FastAPI"
  fi
  req="$(grep -rIn --include='*.py' -E '^[[:space:]]*(import requests|from requests)' "$d/app" 2>/dev/null || true)"
  [ -n "$req" ] && mal "Se usa requests (prohibido)" || ok "Sin requests"
  # Pruebas: al menos 8 funciones test_
  n=$(grep -rIhE --include='test_*.py' '^[[:space:]]*(async )?def test_' "$d/tests" 2>/dev/null | wc -l)
  [ "$n" -ge 8 ] && ok "$n pruebas (minimo 8)" || { [ -d "$d/tests" ] && mal "Solo $n pruebas (minimo 8)" || pend "Sin carpeta tests/"; }
  # README con las dos tablas que se evaluan
  if [ -f "$d/README.md" ]; then
    grep -qi 'SLO' "$d/README.md" && ok "README con SLI/SLO" || pend "README sin la seccion SLI/SLO"
    grep -qiE 'ámbito|ambito' "$d/README.md" && ok "README con tabla de ambitos" || pend "README sin la tabla de ambitos"
  fi
done

echo; echo "== Plataforma, pruebas y documentacion =="
req_f() { [ -e "$1" ] && ok "$2" || pend "$2 (falta $1)"; }
req_f plataforma/keycloak                    "A08 Realm de Keycloak"
req_f plataforma/perimetro                   "A09 Perimetro Traefik"
req_f compose.obs.yaml                       "A12 Pila de observabilidad"
req_f docker-compose.yml                     "A12 docker-compose.yml"
req_f scripts/e2e.sh                         "A12 e2e.sh"
req_f docs/E2E.md                            "A12 bitacora de integracion"
req_f docs/SEGURIDAD.md                      "A11 SEGURIDAD.md (matriz ambito x operacion, OWASP)"
req_f docs/SLO.md                            "A11 SLO.md"
req_f tests/helpers_jwt.py                   "A10 tokens de prueba"
req_f .github/workflows/ci.yml               "A10 CI"
req_f config-repo/CHANGELOG.md               "A07 CHANGELOG de claves"
nadr=$(ls docs/arquitectura/adr/*.md 2>/dev/null | wc -l)
[ "$nadr" -ge 8 ] && ok "$nadr ADR (minimo 8: 3 del Parcial 1 + 5 nuevas)" || pend "Solo $nadr ADR (minimo 8)"

echo; echo "Resumen: $errores error(es), $pendientes pendiente(s)."
[ "$errores" -gt 0 ] && exit 1
[ "$ESTRICTO" -eq 1 ] && [ "$pendientes" -gt 0 ] && { echo "Modo estricto: hay elementos pendientes."; exit 1; }
exit 0
