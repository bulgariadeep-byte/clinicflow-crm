#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p logs data
PORT="${CLINICFLOW_PORT:-8099}"
HOST="${CLINICFLOW_HOST:-0.0.0.0}"
if [ -f logs/clinicflow.pid ] && kill -0 "$(cat logs/clinicflow.pid)" 2>/dev/null; then
  echo "ClinicFlow already running (PID $(cat logs/clinicflow.pid)) on port $PORT"
  exit 0
fi
nohup python3 -m uvicorn app.main:app --host "$HOST" --port "$PORT" > logs/clinicflow.log 2>&1 &
echo $! > logs/clinicflow.pid
sleep 2
if kill -0 "$(cat logs/clinicflow.pid)" 2>/dev/null; then
  echo "ClinicFlow started (PID $(cat logs/clinicflow.pid)) on http://127.0.0.1:$PORT"
else
  echo "Failed to start ClinicFlow. Check logs/clinicflow.log"
  cat logs/clinicflow.log
  exit 1
fi
