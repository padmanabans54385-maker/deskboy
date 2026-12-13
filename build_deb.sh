#!/usr/bin/env bash
# Build deskboy_<version>_all.deb in the parent folder.
set -euo pipefail
src="$(cd "$(dirname "$0")" && pwd)"
version=2.1
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT
chmod 755 "$root"
mkdir -p "$root/DEBIAN" "$root/usr/share/deskboy" "$root/usr/bin" "$root/usr/share/applications" \
         "$root/usr/share/icons/hicolor/256x256/apps"
cp -r "$src/core.py" "$src/deskboy.py" "$src/studio.py" "$src/icon.png" "$src/frames" "$root/usr/share/deskboy/"
cp "$src/icon.png" "$root/usr/share/icons/hicolor/256x256/apps/deskboy.png"
printf '#!/bin/sh\nexec /usr/bin/python3 /usr/share/deskboy/studio.py "$@"\n' > "$root/usr/bin/deskboy"
printf '#!/bin/sh\nexec /usr/bin/python3 /usr/share/deskboy/deskboy.py "$@"\n' > "$root/usr/bin/deskboy-pet"
chmod 755 "$root/usr/bin/deskboy" "$root/usr/bin/deskboy-pet"
cat > "$root/usr/share/applications/deskboy.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Deskboy
Comment=A little boy who lives on your desktop
Exec=deskboy
Icon=deskboy
Terminal=false
Categories=Game;Amusement;
StartupWMClass=Deskboy
DESKTOP
cat > "$root/DEBIAN/control" <<CONTROL
Package: deskboy
Version: $version
Architecture: all
Maintainer: Deskboy <deskboy@localhost>
Depends: python3, python3-pyqt5, x11-utils
Section: games
Priority: optional
Description: A little boy who lives on your desktop
 An animated desktop pet with a settings application.
CONTROL
find "$root/usr/share" -type d -exec chmod 755 {} +
find "$root/usr/share" -type f -exec chmod 644 {} +
dpkg-deb --root-owner-group --build "$root" "$src/../deskboy_${version}_all.deb"
