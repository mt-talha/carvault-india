#!/usr/bin/env bash
set -euo pipefail

# CarVault India — Sync code (+ optional PostgreSQL DB dump) & rebuild/restart Docker Compose on remote server
# Usage:
#   ./deploy.sh               # Sync code and rebuild all services
#   ./deploy.sh --with-db     # Sync local PostgreSQL dump + JSON snapshots + code, rebuild, and verify
#   ./deploy.sh frontend      # Sync code and rebuild/restart only frontend
#   ./deploy.sh backend       # Sync code and rebuild/restart only backend

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REMOTE_HOST="${CARVAULT_DEPLOY_HOST:-deploy@your-server-ip}"
REMOTE_DIR="${CARVAULT_DEPLOY_DIR:-~/carvault}"
PASS_FILE="${CARVAULT_SSH_PASS_FILE:-$HOME/.ssh/.pass}"
WITH_DB=0
SERVICE=""

for arg in "$@"; do
  case "$arg" in
    --with-db) WITH_DB=1 ;;
    frontend|backend|postgres) SERVICE="$arg" ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 1
      ;;
  esac
done

if ! command -v sshpass >/dev/null 2>&1; then
  echo "Error: sshpass is required (e.g. brew install hudochenkov/sshpass/sshpass)" >&2
  exit 1
fi

if [[ ! -f "$PASS_FILE" ]]; then
  echo "Error: SSH password file not found at $PASS_FILE" >&2
  exit 1
fi

SSH_OPTS="-o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new"

echo "==> Syncing $ROOT_DIR -> $REMOTE_HOST:$REMOTE_DIR/"
rsync -az --delete \
  --exclude 'myenv' \
  --exclude '.git' \
  --exclude '__pycache__' \
  --exclude '*.pyc' \
  --exclude 'frontend/node_modules' \
  --exclude 'frontend/.next' \
  --exclude 'frontend/.env.local' \
  --exclude 'data/' \
  --exclude '*.docx' \
  --exclude '.env' \
  -e "sshpass -f $PASS_FILE ssh $SSH_OPTS" \
  "$ROOT_DIR/" "$REMOTE_HOST:$REMOTE_DIR/"

if [[ $WITH_DB -eq 1 ]]; then
  echo "==> Deploying PostgreSQL database & JSON snapshots..."
  bash "$ROOT_DIR/scripts/deploy_db.sh"
fi

echo "==> Rebuilding and restarting Docker Compose${SERVICE:+ ($SERVICE)} on $REMOTE_HOST..."
sshpass -f "$PASS_FILE" ssh $SSH_OPTS "$REMOTE_HOST" "bash -s" -- "$REMOTE_DIR" "$SERVICE" <<'REMOTE'
set -euo pipefail
cd "$1"
SERVICE="${2:-}"

if [[ -n "$SERVICE" ]]; then
  docker compose up -d --build "$SERVICE"
else
  docker compose up -d --build
fi

sleep 4
docker compose ps

echo "==> Health checks"
curl -fsS -o /dev/null -w "frontend: %{http_code}\n" http://127.0.0.1:5050/login
ICON_CODE="$(curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:5050/icon.svg)"
echo "icon.svg: $ICON_CODE"
test "$ICON_CODE" = "200"
docker exec carvault_backend python3 -c "import urllib.request, json; h=json.loads(urllib.request.urlopen('http://127.0.0.1:8100/api/health').read()); c=json.loads(urllib.request.urlopen('http://127.0.0.1:8100/api/cars?limit=1').read()); hl=json.loads(urllib.request.urlopen('http://127.0.0.1:8100/api/highlights?limit=1').read()); print('backend:', h['status'], 'db:', h['db_engine'], 'indexed:', h['indexed_listings'], 'great_deals:', hl['stats']['total_great_deals'], 'sample_ok:', len(c['items'])>=1)"
REMOTE

echo "==> Deploy complete!"
