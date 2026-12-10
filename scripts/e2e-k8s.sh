#!/usr/bin/env bash
set -euo pipefail
repo="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo"

if [[ -n "${E2E_PYTHON:-}" ]]; then
  exec "$E2E_PYTHON" scripts/e2e_k8s.py "$@"
fi
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys' >/dev/null 2>&1; then
  exec python3 scripts/e2e_k8s.py "$@"
fi
exec python scripts/e2e_k8s.py "$@"
