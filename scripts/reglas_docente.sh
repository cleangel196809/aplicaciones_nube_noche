#!/usr/bin/env bash
# Corre los dos verificadores del docente y decide qué detiene la tubería (A10, etapa «reglas»).
#
# - Un [ERROR] de las reglas globales (un .env, una credencial escrita en el código, una capa de
#   servicio que importa FastAPI...) o de un servicio que SE DESPLIEGA detiene la tubería.
# - Un [ERROR] de un servicio que todavía no se despliega (no tiene k8s/kustomization.yaml: en el
#   clúster lo reemplaza su simulador, ADR-0004) sale como aviso con el nombre del servicio. Esa
#   carpeta no se construye ni se despliega, y arreglarla le toca a su dueño.
#
#   bash scripts/reglas_docente.sh      # sale con 1 si hay algún error que detiene
set -uo pipefail
cd "$(dirname "$0")/.."
en_ci="${GITHUB_ACTIONS:-false}"
fallo=0

for v in scripts/verificar_estructura.sh scripts/verificar_parcial2.sh; do
  [ "$en_ci" = true ] && echo "::group::$v"
  salida="$(bash "$v" 2>&1)"
  echo "$salida"
  [ "$en_ci" = true ] && echo "::endgroup::"

  # Una línea «servicio<TAB>mensaje» por cada [ERROR]. El servicio es el del último «- <nombre>»
  # que imprimió el verificador; un «== sección ==» nuevo lo borra ("-" = regla global o plataforma).
  while IFS=$'\t' read -r svc mensaje; do
    [ -n "$svc" ] || continue
    if [ "$svc" != "-" ] && [ ! -f "servicios/$svc/k8s/kustomization.yaml" ]; then
      echo "AVISO · $v · $svc no se despliega (lo reemplaza su simulador): $mensaje"
      [ "$en_ci" = true ] && echo "::warning title=$svc no se despliega (ADR-0004)::$mensaje"
    else
      [ "$svc" = "-" ] && svc="regla global"
      echo "ERROR · $v · $svc: $mensaje"
      [ "$en_ci" = true ] && echo "::error title=$svc::$mensaje"
      fallo=1
    fi
  done < <(printf '%s\n' "$salida" | awk '
    /^== /                { svc = "" }
    /^- [A-Za-z0-9_-]+$/  { svc = $2 }
    /\[ERROR\]/           { m = $0; sub(/^.*\[ERROR\][ \t]*/, "", m); print (svc == "" ? "-" : svc) "\t" m }')
done

echo
if [ "$fallo" -eq 0 ]; then
  echo "Reglas del docente: nada que detenga la tubería."
else
  echo "Reglas del docente: hay errores que detienen la tubería."
fi
exit "$fallo"
