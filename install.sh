#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Installs the helper (as a systemd user service) and the SignalRGB plugin. No root needed.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bin="$HOME/.local/bin/amdgpu-rgbd"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
docs="$(xdg-user-dir DOCUMENTS 2>/dev/null || true)"
[ -n "$docs" ] || docs="$HOME/Documents"
plugins="$docs/WhirlwindFX/Plugins"
force=0
[ "${1:-}" = "--force" ] && force=1

command -v python3 >/dev/null || { echo "python3 is required."; exit 1; }

echo "Checking for a supported card ..."
if ! python3 -I "$here/daemon/amdgpu_rgbd.py" probe; then
    echo
    echo "No working card was found (see above)."
    echo "  - Permission denied: add yourself to the 'i2c' group, or install SignalRGB's udev rules."
    echo "  - No /dev/i2c-N: load the module with 'sudo modprobe i2c-dev'."
    [ "$force" = 1 ] || { echo "Fix that and run again, or use './install.sh --force' to install anyway."; exit 1; }
fi

mkdir -p "$(dirname "$bin")" "$unit_dir" "$plugins"
install -m 755 "$here/daemon/amdgpu_rgbd.py" "$bin"
install -m 644 "$here/systemd/amdgpu-rgbd.service" "$unit_dir/amdgpu-rgbd.service"
install -m 644 "$here/plugin/Gigabyte_RX_7000_Series_Linux.js" "$plugins/Gigabyte_RX_7000_Series_Linux.js"

systemctl --user daemon-reload
systemctl --user enable --now amdgpu-rgbd.service
sleep 1
systemctl --user --no-pager --lines=3 status amdgpu-rgbd.service || true

echo
echo "Done. Helper: $bin (service: amdgpu-rgbd). Plugin: $plugins"
echo "Now quit SignalRGB completely and start it again. The card shows up under Devices."
