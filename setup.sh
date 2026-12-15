#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
  echo "Install Python 3.10 or newer and its venv module first." >&2
  exit 1
fi
if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null; then
  echo "Video previews need FFmpeg. On Ubuntu run sudo apt install ffmpeg."
fi
if ! command -v codex >/dev/null; then
  echo "The offline demo works without Codex. To sort photos run npm install -g @openai/codex and codex login."
fi
python3 -m venv .venv
.venv/bin/python -m pip install --quiet -r requirements.txt
touch .venv/.sorter-ready
echo "Ready. Run ./start.sh --demo or ./start.sh for your photos."
