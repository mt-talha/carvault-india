#!/usr/bin/env bash
set -euo pipefail

# Launch the CarVault Local DevOps Console UI on http://127.0.0.1:8787
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PORT="${DEVOPS_PORT:-8787}"
PY=""
for cand in "$ROOT_DIR/myenv/bin/python3" "$(command -v python3 || true)"; do
  if [[ -n "$cand" && -x "$cand" ]] && "$cand" -c "import psycopg" >/dev/null 2>&1; then
    PY="$cand"
    break
  fi
done
if [[ -z "$PY" ]]; then
  PY="${ROOT_DIR}/myenv/bin/python3"
  [[ -x "$PY" ]] || PY="python3"
fi

# Stop any stale DevOps console already bound to $PORT so code edits take effect cleanly
if command -v lsof >/dev/null 2>&1; then
  OLD_PIDS="$(lsof -tiTCP:"$PORT" -sTCP:LISTEN 2>/dev/null || true)"
  if [[ -n "$OLD_PIDS" ]]; then
    kill $OLD_PIDS 2>/dev/null || true
    sleep 0.4
  fi
fi

if [[ "${1:-}" != "--no-open" ]] && command -v open >/dev/null 2>&1; then
  (sleep 1 && open "http://127.0.0.1:$PORT") >/dev/null 2>&1 &
fi

exec "$PY" scripts/devops_console.py --port "$PORT"
