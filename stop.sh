#!/usr/bin/env bash
set -e

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$APP_DIR/data/server.pid"

if [ -f "$PID_FILE" ]; then
  PID="$(cat "$PID_FILE")"
  if kill -0 "$PID" >/dev/null 2>&1; then
    kill "$PID"
    echo "Stopped AntiHuman (PID $PID)."
  else
    echo "AntiHuman process $PID is not running."
  fi
  rm -f "$PID_FILE"
else
  echo "No PID file found at $PID_FILE."
fi
