#!/usr/bin/env bash
# Genera los archivos de entorno para `docker compose up` (solo si no existen).
# La clave es aleatoria y vive únicamente en env/*.env, que .gitignore excluye del repositorio.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p env
if [[ -f env/bd.env && -f env/app.env ]]; then
  echo "env/bd.env y env/app.env ya existen: no se tocan"
  exit 0
fi
clave="$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')"
printf 'POSTGRES_PASSWORD=%s\n' "$clave" > env/bd.env
printf 'CONFIABILIDAD_URL_BD=postgresql+psycopg://confiabilidad:%s@confiabilidad-bd:5432/confiabilidad\n' "$clave" > env/app.env
echo "Listo: env/bd.env y env/app.env creados (clave aleatoria, no versionada)"
