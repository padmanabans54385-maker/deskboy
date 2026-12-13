#!/usr/bin/env bash
# Remove Deskboy from the current user's account.
pkill -f "deskboy/deskboy.py" 2>/dev/null || true
rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/deskboy" "${XDG_CONFIG_HOME:-$HOME/.config}/deskboy"
rm -f "$HOME/.local/bin/deskboy" "$HOME/.local/share/applications/deskboy.desktop" \
      "$HOME/.config/autostart/deskboy.desktop"
echo "Deskboy has moved out."
