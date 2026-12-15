#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PORT="${PORT:-8765}"
URL="http://127.0.0.1:$PORT/"
if [[ ! -x .venv/bin/python || ! -f .venv/.sorter-ready || requirements.txt -nt .venv/.sorter-ready ]]; then
  ./setup.sh
fi
if [[ "${1:-}" == "--demo" ]]; then
  if [[ ! -f dashboard/demo/labels.json || scripts/demo.py -nt dashboard/demo/labels.json || categories.json -nt dashboard/demo/labels.json ]]; then
    .venv/bin/python scripts/demo.py
  fi
  URL="${URL}?demo&auto"
fi
open_dashboard() {
  echo "Open $URL"
  if [[ "${NO_BROWSER:-0}" == 1 ]]; then return; fi
  if [[ "$(uname)" == Darwin ]]; then open "$URL"
  elif command -v xdg-open >/dev/null; then xdg-open "$URL"
  else .venv/bin/python -m webbrowser "$URL"; fi
}
if .venv/bin/python - "$PORT" <<'PY'
import json, sys, urllib.request
try:
    with urllib.request.urlopen(f"http://127.0.0.1:{int(sys.argv[1])}/api/state", timeout=2) as response:
        sys.exit(0 if json.load(response).get("app") == "chatgpt-photo-sorter" else 2)
except (OSError, ValueError, AttributeError):
    sys.exit(1)
PY
then
  open_dashboard
  exit 0
elif [[ $? == 2 ]]; then
  echo "Port $PORT is busy. Try PORT=8766 ./start.sh" >&2
  exit 1
fi
(sleep 1; open_dashboard) &
exec .venv/bin/python scripts/server.py
