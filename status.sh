#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
PORT="${CLINICFLOW_PORT:-8099}"
if [ -f logs/clinicflow.pid ] && kill -0 "$(cat logs/clinicflow.pid)" 2>/dev/null; then
  echo "RUNNING (PID $(cat logs/clinicflow.pid))"
  curl -fsS "http://127.0.0.1:$PORT/api/v1/health" && echo ""
else
  echo "STOPPED"
fi
