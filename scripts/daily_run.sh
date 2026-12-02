#!/usr/bin/env bash
# Daily batch: fetch all sources, score, prefetch open interest, rebuild web/dashboard.html.
# Usage: scripts/daily_run.sh   (schedule with cron or launchd; see README "Daily batch job")
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p logs
PY="${FNO_PYTHON:-}"
if [ -z "$PY" ]; then
  if [ -x ".venv/bin/python" ]; then PY=".venv/bin/python"; else PY="$(command -v python3 || command -v python)"; fi
fi
STAMP="$(date +%Y-%m-%d_%H%M)"
{
  echo "=== F&O Radar daily run $STAMP ==="
  "$PY" run_all.py --oi
  echo "exit code: $?"
} >> "logs/daily_$(date +%Y-%m).log" 2>&1
