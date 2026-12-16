#!/usr/bin/env bash
# Altruist Bot installer: checks dependencies and adds a launcher (and
# optionally autostart) pointing at this checkout. No root needed.
#
#   ./install.sh               install launcher
#   ./install.sh --autostart   install launcher + start on login
#   ./install.sh --uninstall   remove launcher, autostart and (optionally) settings
set -euo pipefail

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP=altruist-bot
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
AUTO="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"

if [[ "${1:-}" == "--uninstall" ]]; then
    rm -f "$APPS/$APP.desktop" "$AUTO/$APP.desktop"
    echo "Removed launcher and autostart entry."
    read -r -p "Also delete settings and history? [y/N] " a
    if [[ "$a" =~ ^[Yy]$ ]]; then
        rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/$APP" "${XDG_DATA_HOME:-$HOME/.local/share}/$APP"
        echo "Settings and history deleted."
    fi
    exit 0
fi

PY="$(command -v python3 || true)"
if [[ -z "$PY" ]]; then
    echo "python3 not found." >&2; exit 1
fi
if ! "$PY" -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
    echo "Python 3.9 or newer is required." >&2; exit 1
fi
if ! "$PY" -c 'import gi, cairo; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk' 2>/dev/null; then
    cat >&2 <<'EOF'
Missing GTK 3 Python bindings. Install them with your package manager:
  Debian/Ubuntu/Mint:  sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0
  Fedora:              sudo dnf install python3-gobject python3-cairo gtk3
  Arch:                sudo pacman -S python-gobject python-cairo gtk3
  openSUSE:            sudo zypper install python3-gobject python3-gobject-cairo typelib-1_0-Gtk-3_0
Optional, for "Use my location": the GeoClue 2 typelib (gir1.2-geoclue-2.0 / geoclue2).
EOF
    exit 1
fi
command -v notify-send >/dev/null || echo "Note: notify-send not found; alerts will only show on the robot."
if ! "$PY" -c 'import gi
for n, v in (("XApp", "1.0"), ("AyatanaAppIndicator3", "0.1")):
    try:
        gi.require_version(n, v); break
    except ValueError:
        pass
else:
    raise SystemExit(1)' 2>/dev/null; then
    echo "Note: no tray library found, so the tray icon is disabled. On Debian/Ubuntu/Pop!_OS: sudo apt install gir1.2-ayatanaappindicator3-0.1"
fi

mkdir -p "$APPS"
"$PY" "$DIR/run.py" --install-launcher
if [[ "${1:-}" == "--autostart" ]]; then
    mkdir -p "$AUTO"
    "$PY" "$DIR/run.py" --install-autostart
fi
echo "Done. Start it from your app menu (\"Altruist Bot\") or run: $PY $DIR/run.py"
