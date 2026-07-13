#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .venv/bin/activate ]]; then
  echo "Erro: ambiente .venv ausente. Execute scripts/setup.sh primeiro." >&2
  exit 1
fi

# shellcheck disable=SC1091
source .venv/bin/activate

HOST="${COUNCIL_HOST:-127.0.0.1}"
PORT="${COUNCIL_PORT:-8765}"
HEALTH_HOST="$HOST"
if [[ "$HOST" == "0.0.0.0" || "$HOST" == "::" ]]; then
  HEALTH_HOST="127.0.0.1"
fi
URL="http://${HEALTH_HOST}:${PORT}"

export COUNCIL_OPEN_BROWSER=0
export BROWSER_AUTO_OPEN=0
python -m app &
SERVER_PID=$!

cleanup() {
  if kill -0 "$SERVER_PID" 2>/dev/null; then
    kill -TERM "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

open_browser() {
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL" >/dev/null 2>&1 || true
  elif command -v open >/dev/null 2>&1; then
    open "$URL" >/dev/null 2>&1 || true
  else
    echo "Abra no navegador: $URL"
  fi
}

for _ in {1..80}; do
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    wait "$SERVER_PID"
    exit $?
  fi
  if python - "$URL/api/health" <<'PY' >/dev/null 2>&1
import sys
import urllib.request

with urllib.request.urlopen(sys.argv[1], timeout=1) as response:
    raise SystemExit(0 if response.status == 200 else 1)
PY
  then
    open_browser
    wait "$SERVER_PID"
    exit $?
  fi
  sleep 0.25
done

echo "Erro: o servidor nao respondeu em ${URL}/api/health." >&2
exit 1
