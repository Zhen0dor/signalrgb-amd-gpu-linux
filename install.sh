#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
# Installs the helper and the SignalRGB plugin for the current user. No root needed.
#   ./install.sh            normal install
#   ./install.sh --force    install even if no card was detected
# Set SIGNALRGB_PLUGIN_DIR if your SignalRGB reads plugins from somewhere else.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bin="$HOME/.local/bin/amdgpu-rgbd"
config="${XDG_CONFIG_HOME:-$HOME/.config}"
docs="$(xdg-user-dir DOCUMENTS 2>/dev/null || true)"
[ -n "$docs" ] || docs="$HOME/Documents"
plugins="${SIGNALRGB_PLUGIN_DIR:-$docs/WhirlwindFX/Plugins}"

command -v python3 >/dev/null || { echo "python3 is required."; exit 1; }

echo "Checking for a supported card ..."
if ! python3 -I "$here/daemon/amdgpu_rgbd.py" probe; then
    cat <<'MSG'

No working card was found (see above). Common fixes:
  * "Permission denied": let your user open /dev/i2c-*, then log out and in again:
        sudo groupadd -f i2c && sudo usermod -aG i2c "$USER"
        echo 'KERNEL=="i2c-[0-9]*", GROUP="i2c", MODE="0660"' | sudo tee /etc/udev/rules.d/71-i2c-access.rules
        sudo udevadm control --reload && sudo udevadm trigger
  * No /dev/i2c-* at all: sudo modprobe i2c-dev
        (permanent: echo i2c-dev | sudo tee /etc/modules-load.d/i2c-dev.conf)
MSG
    [ "${1:-}" = "--force" ] || { echo "Run ./install.sh again afterwards, or use --force to install anyway."; exit 1; }
fi

mkdir -p "$(dirname "$bin")" "$plugins"
install -m 755 "$here/daemon/amdgpu_rgbd.py" "$bin"
install -m 644 "$here/plugin/Gigabyte_RX_7000_Series_Linux.js" "$plugins/Gigabyte_RX_7000_Series_Linux.js"

if systemctl --user show-environment >/dev/null 2>&1; then
    mkdir -p "$config/systemd/user"
    install -m 644 "$here/systemd/amdgpu-rgbd.service" "$config/systemd/user/amdgpu-rgbd.service"
    systemctl --user daemon-reload
    systemctl --user enable amdgpu-rgbd.service
    systemctl --user restart amdgpu-rgbd.service
    how="systemd user service 'amdgpu-rgbd'"
else
    # No systemd (or no user session): start it with your desktop session instead.
    mkdir -p "$config/autostart"
    cat > "$config/autostart/amdgpu-rgbd.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=amdgpu-rgbd
Comment=Gigabyte Radeon RGB helper for SignalRGB
Exec=$bin run
Terminal=false
DESKTOP
    pkill -f "$bin run" 2>/dev/null || true
    mkdir -p "${XDG_STATE_HOME:-$HOME/.local/state}"
    nohup "$bin" run >>"${XDG_STATE_HOME:-$HOME/.local/state}/amdgpu-rgbd.log" 2>&1 &
    how="desktop autostart entry (no systemd found)"
fi

echo
echo "Installed: helper $bin ($how)"
echo "           plugin $plugins/Gigabyte_RX_7000_Series_Linux.js"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "Note: ~/.local/bin is not in your PATH, so run the helper as $bin" ;; esac
echo
echo "Now quit SignalRGB completely and start it again. The card shows up under Devices."
