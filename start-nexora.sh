#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [[ -x .venv/bin/python ]]; then
  python_bin="$PWD/.venv/bin/python"
elif [[ -x ../../work/venv/bin/python ]]; then
  python_bin="$(cd ../../work/venv/bin && pwd -P)/python"
else
  echo "Python-afhankelijkheden ontbreken. Maak eerst een venv: python -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi
echo "Nexora is running at http://127.0.0.1:8768/ — keep this window open."
export NEXORA_LOCAL_MODE=1
exec "$python_bin" -m uvicorn app.main:app --host 127.0.0.1 --port 8768
