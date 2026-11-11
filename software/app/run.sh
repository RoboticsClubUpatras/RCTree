#!/usr/bin/env bash
# macOS / Linux: creates a virtual environment on first run, then starts the app.
#   ./run.sh            native window
#   ./run.sh --browser  in the web browser
set -euo pipefail
cd "$(dirname "$0")"
PY=${PYTHON:-}
if [ -z "$PY" ]; then
  for p in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$p" >/dev/null && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
      PY=$p; break
    fi
  done
fi
[ -n "$PY" ] || { echo "Python 3.10+ is required"; exit 1; }
if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up the app (one time, a minute or two)..."
  "$PY" -m venv .venv
  .venv/bin/pip install --upgrade pip >/dev/null
fi
# (re)install when the dependencies changed
if [ ! -f .venv/.installed ] || [ pyproject.toml -nt .venv/.installed ]; then
  .venv/bin/pip install -q -e . && touch .venv/.installed
fi
exec .venv/bin/python -m rctree_app "$@"
