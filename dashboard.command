#!/usr/bin/env bash
# RCTree control dashboard: the one command to start it.
#   macOS:  double-click this file in Finder, or run ./dashboard.command
#   Linux:  ./dashboard.command
#   Windows: double-click dashboard.bat
# Options: --browser (web browser instead of a window), --background (tray only)
# First run sets up a Python environment in software/app/.venv (Python 3.10+).
# If RCTree is already running (e.g. in the menu bar), this just opens its window.
# No Python? Use the packaged app instead (software/app/README.md).
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
exec "$HERE/software/app/run.sh" "$@"
