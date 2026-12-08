#!/usr/bin/env bash
set -euo pipefail

# Sync minimal serving PostgreSQL tables + mileage_reference.json to remote server.
# Preserves remote chat_sessions, chat_messages, and chat_history unless --include-sessions is passed,
# and omits Mac-only ETL artifacts (etl_changelog, listings.json, etl_report.json) unless --with-etl-artifacts is passed.
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REMOTE_HOST="${CARVAULT_DEPLOY_HOST:-deploy@your-server-ip}"
REMOTE_DIR="${CARVAULT_DEPLOY_DIR:-~/carvault}"
PASS_FILE="${CARVAULT_SSH_PASS_FILE:-$HOME/.ssh/.pass}"
PG_CONTAINER="${CARVAULT_PG_CONTAINER:-carvault_postgres}"
SSH_OPTS="-o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new"
INCLUDE_SESSIONS=0
WITH_ETL_ARTIFACTS=0

for arg in "$@"; do
  case "$arg" in
    --include-sessions) INCLUDE_SESSIONS=1 ;;
    --with-etl-artifacts) WITH_ETL_ARTIFACTS=1 ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

if ! command -v sshpass >/dev/null 2>&1; then
  echo "Error: sshpass is required" >&2
  exit 1
fi
if [[ ! -f "$PASS_FILE" ]]; then
  echo "Error: SSH password file not found at $PASS_FILE" >&2
  exit 1
fi
if ! docker exec "$PG_CONTAINER" pg_isready -U carvault -d carvault >/dev/null 2>&1; then
  echo "Error: Local $PG_CONTAINER is not ready. Start Docker Compose locally first." >&2
  exit 1
fi

TMP_DUMP="$(mktemp -t carvault_pg_XXXXXX).dump"
trap 'rm -f "$TMP_DUMP"' EXIT

echo "==> [1/4] Dumping local PostgreSQL ($PG_CONTAINER)..."
LOCAL_LISTINGS="$(docker exec "$PG_CONTAINER" psql -U carvault -d carvault -Atc "SELECT COUNT(*) FROM listings WHERE is_active = 1;")"
LOCAL_INDEXED="$(docker exec "$PG_CONTAINER" psql -U carvault -d carvault -Atc "SELECT COUNT(*) FROM car_search_index;")"
DUMP_ARGS=(
  -n public
  -t listings
  -t car_search_index
  -t price_history
  -t price_history_id_seq
  -t etl_runs
  -t etl_runs_run_id_seq
  -t site_runs
  -t site_runs_id_seq
)
if [[ $WITH_ETL_ARTIFACTS -eq 1 ]]; then
  DUMP_ARGS+=(-t etl_changelog -t etl_changelog_id_seq)
fi
if [[ $INCLUDE_SESSIONS -eq 1 ]]; then
  DUMP_ARGS+=(-t chat_sessions -t chat_messages -t chat_messages_id_seq -t chat_history -t chat_history_id_seq)
else
  echo "    (preserving remote chat_sessions, chat_messages, and chat_history)"
fi
docker exec "$PG_CONTAINER" pg_dump -U carvault "${DUMP_ARGS[@]}" -Fc carvault > "$TMP_DUMP"
ls -lh "$TMP_DUMP"

echo "==> [2/4] Syncing serving files & PG dump to $REMOTE_HOST..."
DATA_FILES=(mileage_reference.json)
if [[ $WITH_ETL_ARTIFACTS -eq 1 ]]; then
  DATA_FILES+=(listings.json etl_report.json)
fi

JSON_FILES=()
for f in "${DATA_FILES[@]}"; do
  if [[ -f "$ROOT_DIR/data/$f" ]]; then
    JSON_FILES+=("$ROOT_DIR/data/$f")
  fi
done

if [[ $WITH_ETL_ARTIFACTS -eq 0 ]]; then
  sshpass -f "$PASS_FILE" ssh $SSH_OPTS "$REMOTE_HOST" "mkdir -p $REMOTE_DIR/data && rm -f $REMOTE_DIR/data/listings.json $REMOTE_DIR/data/etl_report.json"
else
  sshpass -f "$PASS_FILE" ssh $SSH_OPTS "$REMOTE_HOST" "mkdir -p $REMOTE_DIR/data"
fi
if [[ ${#JSON_FILES[@]} -gt 0 ]]; then
  rsync -az -e "sshpass -f \"$PASS_FILE\" ssh $SSH_OPTS" "${JSON_FILES[@]}" "$REMOTE_HOST:$REMOTE_DIR/data/"
fi
rsync -az -e "sshpass -f \"$PASS_FILE\" ssh $SSH_OPTS" "$TMP_DUMP" "$REMOTE_HOST:/tmp/carvault_pg.dump"

echo "==> [3/4] Starting remote postgres container and restoring dump..."
sshpass -f "$PASS_FILE" ssh $SSH_OPTS "$REMOTE_HOST" bash -s -- "$REMOTE_DIR" "$LOCAL_LISTINGS" "$LOCAL_INDEXED" "$WITH_ETL_ARTIFACTS" <<'REMOTE'
set -euo pipefail
cd "$1"
EXPECTED_LISTINGS="$2"
EXPECTED_INDEXED="$3"
KEEP_ETL="$4"
chmod 644 data/*.json 2>/dev/null || true
rm -f data/inventory.db data/inventory.db-wal data/inventory.db-shm
docker compose up -d postgres
for i in $(seq 1 30); do
  if docker exec carvault_postgres pg_isready -U carvault -d carvault >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
docker exec carvault_postgres psql -U carvault -d carvault -c "CREATE EXTENSION IF NOT EXISTS pg_trgm SCHEMA public;" >/dev/null
if [[ "$KEEP_ETL" -eq 0 ]]; then
  docker exec carvault_postgres psql -U carvault -d carvault -c "DROP TABLE IF EXISTS etl_changelog CASCADE;" >/dev/null
fi
docker exec -i carvault_postgres pg_restore -U carvault -d carvault --clean --if-exists --no-owner --single-transaction < /tmp/carvault_pg.dump
rm -f /tmp/carvault_pg.dump
echo "==> [4/4] Verifying restored remote PostgreSQL counts..."
docker exec carvault_postgres psql -U carvault -d carvault -c "CREATE TABLE IF NOT EXISTS chat_sessions (session_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, filters_json TEXT NOT NULL DEFAULT '{}', last_shown_refs_json TEXT NOT NULL DEFAULT '[]', shortlist_refs_json TEXT NOT NULL DEFAULT '[]'); CREATE TABLE IF NOT EXISTS chat_messages (id BIGSERIAL PRIMARY KEY, session_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, meta_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL); CREATE INDEX IF NOT EXISTS idx_chat_messages_sess ON chat_messages (session_id, id); CREATE TABLE IF NOT EXISTS chat_history (id BIGSERIAL PRIMARY KEY, session_id TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', turn_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, candidates_json TEXT NOT NULL DEFAULT '[]', total_matches INTEGER, ambiguity_json TEXT NOT NULL DEFAULT '[]', questions_json TEXT NOT NULL DEFAULT '[]', suggestions_json TEXT NOT NULL DEFAULT '[]', filters_json TEXT NOT NULL DEFAULT '{}', created_at TEXT NOT NULL); CREATE INDEX IF NOT EXISTS idx_chat_history_sess ON chat_history (session_id, id); CREATE INDEX IF NOT EXISTS idx_chat_history_created ON chat_history (created_at DESC);" >/dev/null
REMOTE_COUNTS="$(docker exec carvault_postgres psql -U carvault -d carvault -AtF '|' -c "SELECT (SELECT COUNT(*) FROM listings WHERE is_active = 1), (SELECT COUNT(*) FROM car_search_index), (SELECT COUNT(*) FROM car_search_index WHERE deal_badge = 'Great Deal'), (SELECT COUNT(*) FROM car_search_index WHERE efficiency_value IS NOT NULL), (SELECT COUNT(*) FROM chat_sessions), (SELECT COUNT(*) FROM chat_messages), (SELECT COUNT(*) FROM chat_history);")"
echo "Remote counts (listings|indexed|great_deals|with_eff|sessions|msgs|history): $REMOTE_COUNTS"
IFS='|' read -r REM_LISTINGS REM_INDEXED _ _ _ _ _ <<< "$REMOTE_COUNTS"
if [[ "$REM_LISTINGS" != "$EXPECTED_LISTINGS" || "$REM_INDEXED" != "$EXPECTED_INDEXED" ]]; then
  echo "Error: Remote DB parity mismatch! Expected listings=$EXPECTED_LISTINGS indexed=$EXPECTED_INDEXED, got listings=$REM_LISTINGS indexed=$REM_INDEXED" >&2
  exit 1
fi
REMOTE

echo "==> Database sync to $REMOTE_HOST complete!"
