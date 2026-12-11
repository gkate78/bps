#!/usr/bin/env bash
# Start BPS on an empty data folder and check it comes up: the sign-in page answers and the new
# database is at the newest migration. Used by CI; safe to run by hand (never touches ~/bps-data).
#   scripts/smoke_test.sh [python]      default python: venv/bin/python, else python3
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="${1:-}"
if [[ -z "$PYTHON" ]]; then
    if [[ -x "$PROJECT_DIR/venv/bin/python" ]]; then PYTHON="$PROJECT_DIR/venv/bin/python"; else PYTHON=python3; fi
fi
DATA_DIR="$(mktemp -d)"
PORT="${SMOKE_PORT:-8765}"
LOG="$DATA_DIR/server.log"
cleanup() { [[ -n "${SERVER_PID:-}" ]] && kill "$SERVER_PID" 2>/dev/null || true; rm -rf "$DATA_DIR"; }
trap cleanup EXIT

cd "$PROJECT_DIR"
DATABASE_DIR="$DATA_DIR" SESSION_SECRET=smoke-test POS_ENABLED=1 OTP_PROVIDER=local COMMS_PROVIDER=local \
    "$PYTHON" -m uvicorn main:app --host 127.0.0.1 --port "$PORT" >"$LOG" 2>&1 &
SERVER_PID=$!

for _ in $(seq 60); do
    if curl -fsS -o /dev/null "http://127.0.0.1:$PORT/auth/signin"; then break; fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then cat "$LOG"; echo "smoke test: the server stopped" >&2; exit 1; fi
    sleep 1
done
curl -fsS -o /dev/null "http://127.0.0.1:$PORT/auth/signin" || { cat "$LOG"; echo "smoke test: no sign-in page" >&2; exit 1; }

"$PYTHON" - "$DATA_DIR/bills_admin.db" <<'PY'
import sqlite3, sys
from alembic.config import Config
from alembic.script import ScriptDirectory

head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
(version,) = sqlite3.connect(sys.argv[1]).execute("SELECT version_num FROM alembic_version").fetchone()
if version != head:
    sys.exit(f"smoke test: new database is at {version}, expected {head}")
print(f"smoke test: OK (sign-in page answers, database at {version})")
PY
