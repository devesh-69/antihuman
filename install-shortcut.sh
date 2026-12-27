#!/usr/bin/env bash
set -e

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ICON_PATH="$APP_DIR/web/icon-256.png"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_FILE="$DESKTOP_DIR/antihuman.desktop"

mkdir -p "$DESKTOP_DIR"

cat >"$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=AntiHuman
Comment=Local-first AI text cleaner and humanizer studio
Exec=$APP_DIR/start.sh
Icon=$ICON_PATH
Terminal=false
Categories=Utility;Office;TextEditor;
StartupNotify=false
EOF

chmod +x "$APP_DIR/start.sh" "$APP_DIR/stop.sh" "$DESKTOP_FILE"
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
fi

echo "Installed AntiHuman app launcher shortcut:"
echo "  $DESKTOP_FILE"
echo "  Icon: $ICON_PATH"
