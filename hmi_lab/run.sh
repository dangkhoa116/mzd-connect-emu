#!/bin/sh
# Linux/macOS: keep MMUI in the foreground; Ctrl+C stops the simulator.
set -eu
cd "$(dirname "$0")"
printf '%s\n' 'Open http://127.0.0.1:8800/simulator/ in your browser.'
exec "${PYTHON:-python3}" fake_mmui.py --carplay "$@"
