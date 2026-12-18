#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -u
config="${XDG_CONFIG_HOME:-$HOME/.config}"
docs="$(xdg-user-dir DOCUMENTS 2>/dev/null || true)"
[ -n "$docs" ] || docs="$HOME/Documents"
plugins="${SIGNALRGB_PLUGIN_DIR:-$docs/WhirlwindFX/Plugins}"
systemctl --user disable --now amdgpu-rgbd.service 2>/dev/null
pkill -f "$HOME/.local/bin/amdgpu-rgbd run" 2>/dev/null
rm -f "$HOME/.local/bin/amdgpu-rgbd" \
      "$config/systemd/user/amdgpu-rgbd.service" \
      "$config/autostart/amdgpu-rgbd.desktop" \
      "$plugins/Gigabyte_RX_7000_Series_Linux.js" \
      "$plugins/Gigabyte_RX_7000_Series_Linux.mjs"
systemctl --user daemon-reload 2>/dev/null
echo "Removed. Restart SignalRGB to drop the device."
