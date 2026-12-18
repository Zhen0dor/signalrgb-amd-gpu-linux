#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -u
docs="$(xdg-user-dir DOCUMENTS 2>/dev/null || true)"
[ -n "$docs" ] || docs="$HOME/Documents"
systemctl --user disable --now amdgpu-rgbd.service 2>/dev/null
rm -f "$HOME/.local/bin/amdgpu-rgbd" \
      "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/amdgpu-rgbd.service" \
      "$docs/WhirlwindFX/Plugins/Gigabyte_RX_7000_Series_Linux.js" \
      "$docs/WhirlwindFX/Plugins/Gigabyte_RX_7000_Series_Linux.mjs"
systemctl --user daemon-reload
echo "Removed. Restart SignalRGB to drop the device."
