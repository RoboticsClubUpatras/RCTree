#!/usr/bin/env bash
# Show the firmware's log output (SEGGER RTT over the ST-LINK, no UART needed).
#   scripts/rtt.sh              follow until Ctrl-C
#   scripts/rtt.sh --reset -t 30
# Don't run it while `west flash` / `west debug` is using the probe.
set -euo pipefail
cd "$(dirname "$0")/.."
exec "${PYTHON:-$HOME/zephyr/.venv/bin/python3}" scripts/rtt_log.py "$@"
