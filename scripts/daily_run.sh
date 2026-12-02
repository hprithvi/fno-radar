#!/usr/bin/env bash
# Local daily job (fallback if GitHub's runners are blocked by a source): runs run_all.py --daily.
# Set FNO_PUSH=1 to commit data/ and push, so Streamlit Cloud picks it up.
# Usage: scripts/daily_run.sh   (schedule with cron or launchd; see README "Running the daily job locally")
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p logs
PY="${FNO_PYTHON:-}"
if [ -z "$PY" ]; then
  if [ -x ".venv/bin/python" ]; then PY=".venv/bin/python"; else PY="$(command -v python3 || command -v python)"; fi
fi
LOG="logs/daily_$(date +%Y-%m).log"
{
  echo "=== F&O Radar daily run $(date +%Y-%m-%d_%H%M) ==="
  "$PY" -m pytest -m live tests/live -q || echo "live tests: some sources failed (see data/status/live_tests.json)"
  "$PY" run_all.py --daily
  echo "exit code: $?"
  if [ "${FNO_PUSH:-0}" = "1" ]; then
    git add -A data/ && { git diff --cached --quiet || { git commit -q -m "data: $(date +%F)" && git push -q; }; }
  fi
} >> "$LOG" 2>&1
