#!/usr/bin/env bash
set -e

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
URL="http://localhost:8000"
DATA_DIR="$APP_DIR/data"
PID_FILE="$DATA_DIR/server.pid"
LOG_FILE="$DATA_DIR/server.log"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required but not installed." >&2
  exit 1
fi

mkdir -p "$DATA_DIR/learning"
chmod 700 "$DATA_DIR" 2>/dev/null || true

# Auto-create virtual environment on a fresh clone
if [ ! -x "$APP_DIR/.venv/bin/python" ]; then
  echo "First-time setup: creating .venv…"
  python3 -m venv "$APP_DIR/.venv"
fi

PY="$APP_DIR/.venv/bin/python"

# Ensure the package is importable (zero-dependency editable install, works offline)
if ! "$PY" -c "import antiwatermark" >/dev/null 2>&1; then
  echo "First-time setup: installing antiwatermark package…"
  "$PY" -m pip install --quiet --no-build-isolation --no-deps -e "$APP_DIR"
fi

is_up() {
  "$PY" -c "import urllib.request; urllib.request.urlopen('$URL/api/health', timeout=1).read()" >/dev/null 2>&1
}

# Start server in background if not already responding
if ! is_up; then
  cd "$APP_DIR"
  nohup "$PY" "$APP_DIR/app.py" >"$LOG_FILE" 2>&1 </dev/null &
  echo $! >"$PID_FILE"

  for _ in $(seq 1 30); do
    if is_up; then
      break
    fi
    sleep 0.2
  done
fi

# Open default browser detached (Linux / macOS / WSL), then exit so terminal can close
if command -v xdg-open >/dev/null 2>&1; then
  nohup xdg-open "$URL" >/dev/null 2>&1 </dev/null &
elif command -v open >/dev/null 2>&1; then
  nohup open "$URL" >/dev/null 2>&1 </dev/null &
elif command -v wslview >/dev/null 2>&1; then
  nohup wslview "$URL" >/dev/null 2>&1 </dev/null &
elif command -v cmd.exe >/dev/null 2>&1; then
  nohup cmd.exe /c start "" "$URL" >/dev/null 2>&1 </dev/null &
else
  echo "AntiHuman is running at $URL"
fi

exit 0
