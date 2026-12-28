#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ -f logs/clinicflow.pid ]; then
  PID="$(cat logs/clinicflow.pid)"
  if kill -0 "$PID" 2>/dev/null; then
    kill "$PID"
    sleep 1
    echo "Stopped ClinicFlow (PID $PID)"
  fi
  rm -f logs/clinicflow.pid
else
  echo "No PID file found."
fi
