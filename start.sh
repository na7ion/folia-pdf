#!/usr/bin/env sh
# Build the front end (if needed) and start Folia on http://127.0.0.1:8600
set -e
root="$(cd "$(dirname "$0")" && pwd)"
[ -f "$root/web/dist/index.html" ] || (cd "$root/web" && npm install && npm run build)
cd "$root/server"
PY="$root/.venv/bin/python"; [ -x "$PY" ] || PY="$root/.venv/Scripts/python"
exec "$PY" -m uvicorn app.main:app --host "${FOLIA_HOST:-127.0.0.1}" --port "${FOLIA_PORT:-8600}" --no-access-log
