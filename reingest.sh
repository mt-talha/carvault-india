#!/usr/bin/env bash
set -euo pipefail

# Flexible CarVault re-ingest pipeline (ETL -> Incremental AI Mileage/EV Range -> PostgreSQL Index -> Model Audit).
# Usage:
#   ./reingest.sh                                   # Full pipeline across all 22 sites (incremental mileage)
#   ./reingest.sh --prune-db                        # Wipe inventory tables first, then run full flow
#   ./reingest.sh --sites cars24 spinny --detail-limit 10
#   ./reingest.sh --skip-crawl                      # Only run incremental mileage AI + index rebuild + audit
#   ./reingest.sh --refresh-ai                      # Force re-evaluate AI mileage models (Gemini 3.8 Flash)
#   ./reingest.sh --force-mileage                   # Rebuild entire mileage_reference.json from scratch
#   ./reingest.sh --local                           # Run using local myenv/python3 against :5433 instead of Docker

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

MODE="auto"
SKIP_CRAWL=0
SKIP_MILEAGE=0
SKIP_INDEX=0
PRUNE_DB=0
PRUNE_SESSIONS=0
CLEAR_MILEAGE_CACHE=0
MILEAGE_ARGS=()
ETL_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --docker) MODE="docker"; shift ;;
    --local) MODE="local"; shift ;;
    --skip-crawl) SKIP_CRAWL=1; shift ;;
    --skip-mileage) SKIP_MILEAGE=1; shift ;;
    --skip-index) SKIP_INDEX=1; shift ;;
    --prune-db) PRUNE_DB=1; shift ;;
    --prune-sessions) PRUNE_SESSIONS=1; shift ;;
    --clear-mileage-cache) CLEAR_MILEAGE_CACHE=1; shift ;;
    --force-mileage) MILEAGE_ARGS+=(--force); shift ;;
    --refresh-ai) MILEAGE_ARGS+=(--refresh-ai); shift ;;
    --refresh-spinny) MILEAGE_ARGS+=(--refresh-spinny); shift ;;
    --sites)
      shift
      SITES_LIST=()
      while [[ $# -gt 0 && ! "$1" =~ ^-- ]]; do
        if [[ "$1" != "all" ]]; then
          SITES_LIST+=("$1")
        fi
        shift
      done
      if [[ ${#SITES_LIST[@]} -gt 0 ]]; then
        ETL_ARGS+=(--sites "${SITES_LIST[@]}")
      fi
      ;;
    *)
      ETL_ARGS+=("$1")
      shift
      ;;
  esac
done

if [[ "$MODE" == "auto" ]]; then
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -qx "carvault_backend"; then
    MODE="docker"
  else
    MODE="local"
  fi
fi

run_py() {
  if [[ "$MODE" == "docker" ]]; then
    docker exec -e GEMINI_GATEWAY_URL="http://host.docker.internal:17000/v1/chat/completions" carvault_backend python3 "$@"
  else
    local PY=""
    for cand in "$SCRIPT_DIR/myenv/bin/python3" "$(command -v python3 || true)"; do
      if [[ -n "$cand" && -x "$cand" ]] && "$cand" -c "import psycopg" >/dev/null 2>&1; then
        PY="$cand"
        break
      fi
    done
    if [[ -z "$PY" ]]; then
      PY="python3"
    fi
    DATABASE_URL="${DATABASE_URL:-postgresql://carvault:carvault@127.0.0.1:5433/carvault}" \
      GEMINI_GATEWAY_URL="${GEMINI_GATEWAY_URL:-http://127.0.0.1:17000/v1/chat/completions}" \
      "$PY" "$@"
  fi
}

echo "==> Re-ingest mode: $MODE"

if [[ $PRUNE_DB -eq 1 ]]; then
  echo "==> [0/4] Pruning PostgreSQL inventory tables..."
  PRUNE_ARGS=()
  if [[ $PRUNE_SESSIONS -eq 1 ]]; then PRUNE_ARGS+=(--include-sessions); fi
  if [[ $CLEAR_MILEAGE_CACHE -eq 1 ]]; then PRUNE_ARGS+=(--clear-mileage-cache); fi
  run_py scripts/prune_db.py "${PRUNE_ARGS[@]+"${PRUNE_ARGS[@]}"}"
fi

if [[ $SKIP_CRAWL -eq 0 ]]; then
  echo "==> [1/4] Running parallel ETL crawl into PostgreSQL..."
  HAS_WORKERS=0
  HAS_SKIP_INDEX=0
  for a in "${ETL_ARGS[@]+"${ETL_ARGS[@]}"}"; do
    if [[ "$a" == "--site-workers" ]]; then HAS_WORKERS=1; fi
    if [[ "$a" == "--skip-index" ]]; then HAS_SKIP_INDEX=1; fi
  done
  if [[ $SKIP_INDEX -eq 0 && $HAS_SKIP_INDEX -eq 0 ]]; then
    ETL_ARGS+=(--skip-index)
  fi
  if [[ $HAS_WORKERS -eq 0 ]]; then
    run_py etl.py --site-workers 8 "${ETL_ARGS[@]+"${ETL_ARGS[@]}"}"
  else
    run_py etl.py "${ETL_ARGS[@]+"${ETL_ARGS[@]}"}"
  fi
else
  echo "==> [1/4] Skipping ETL crawl (--skip-crawl)"
fi

if [[ $SKIP_MILEAGE -eq 0 ]]; then
  echo "==> [2/4] Refreshing incremental mileage/EV range reference (cache -> dealer specs -> new Spinny VDPs -> Gemini 3.8 Flash)..."
  run_py scripts/build_mileage_reference.py "${MILEAGE_ARGS[@]+"${MILEAGE_ARGS[@]}"}"
else
  echo "==> [2/4] Skipping mileage extraction (--skip-mileage)"
fi

if [[ $SKIP_INDEX -eq 0 ]]; then
  echo "==> [3/4] Rebuilding PostgreSQL search index (normalizations, GIN tsvector/pg_trgm, cohort deals)..."
  run_py scripts/rebuild_index.py
else
  echo "==> [3/4] Skipping search index rebuild (--skip-index)"
fi

echo "==> [4/4] Auditing new models & normalization coverage..."
run_py scripts/audit_inventory.py

echo "==> Re-ingest complete."
