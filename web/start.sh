#!/bin/bash
set -euo pipefail
WEB="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$WEB/.." && pwd)"
export SEPSIS_DUCKDB="${SEPSIS_DUCKDB:-$ROOT/sepsis_expr_offline.duckdb}"
PY="$WEB/.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  echo "Missing $PY — create the venv first." >&2
  exit 1
fi
"$PY" -m uvicorn app:app --app-dir "$WEB/backend" --host 127.0.0.1 --port 8765 &
API_PID=$!
cleanup() { kill "$API_PID" 2>/dev/null || true; }
trap cleanup EXIT
cd "$WEB/frontend"
npm run dev -- --host 127.0.0.1 --port 5173
