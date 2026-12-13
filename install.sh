#!/usr/bin/env bash
# Install Deskboy for the current user.  ./install.sh [--autostart]
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
dest="${XDG_DATA_HOME:-$HOME/.local/share}/deskboy"

py=/usr/bin/python3
[ -x "$py" ] || py="$(command -v python3)"

if ! "$py" -c 'import PyQt5.QtWidgets' 2>/dev/null || ! command -v xprop >/dev/null; then
    echo "Installing PyQt5 and xprop (your password may be asked)..."
    if command -v apt-get >/dev/null; then
        sudo apt-get update && sudo apt-get install -y python3-pyqt5 x11-utils
    elif command -v dnf >/dev/null; then
        sudo dnf install -y python3-qt5 xprop
    elif command -v pacman >/dev/null; then
        sudo pacman -S --needed --noconfirm python-pyqt5 xorg-xprop
    elif command -v zypper >/dev/null; then
        sudo zypper install -y python3-qt5 xprop
    else
        echo "Please install PyQt5 and xprop with your package manager, then run this again." >&2
        exit 1
    fi
fi

mkdir -p "$dest" "$HOME/.local/bin" "$HOME/.local/share/applications"
pkill -f "deskboy/deskboy.py" 2>/dev/null || true     # stop an older copy
cp -r "$src/core.py" "$src/deskboy.py" "$src/studio.py" "$src/icon.png" "$src/frames" "$dest/"

cat > "$HOME/.local/bin/deskboy" <<LAUNCH
#!/bin/sh
exec "$py" "$dest/studio.py" "\$@"
LAUNCH
chmod +x "$HOME/.local/bin/deskboy"

entry="$HOME/.local/share/applications/deskboy.desktop"
cat > "$entry" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Deskboy
Comment=A little boy who lives on your desktop
Exec="$HOME/.local/bin/deskboy"
Icon=$dest/icon.png
Terminal=false
Categories=Game;Amusement;
DESKTOP

# autostart runs only the pet, not the settings window
login="$HOME/.config/autostart/deskboy.desktop"
if [ "${1:-}" = "--autostart" ] || [ -e "$login" ]; then
    mkdir -p "$HOME/.config/autostart"
    sed "s|^Exec=.*|Exec=\"$py\" \"$dest/deskboy.py\"|" "$entry" > "$login"
    echo "He will move in every time you log in."
fi

echo "Installed. Open Deskboy from your app menu, or run: ~/.local/bin/deskboy"
