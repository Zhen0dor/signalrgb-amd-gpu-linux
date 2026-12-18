# SignalRGB for Gigabyte Radeon RX 7000 on Linux

Control the RGB of a Gigabyte Radeon RX 7000 card from **SignalRGB for Linux**: canvas sync,
zone mapping, and the card's own Rainbow / Breathing / Wave effects.
Port of [noobsphaire's Windows plugin](https://github.com/noobsphaire/SignalRGB-rx-7000-Series).

SignalRGB for Linux doesn't give plugins access to a graphics card's I2C bus, so this has two parts:
the plugin (what SignalRGB sees) and a small background helper that talks to the card.
`install.sh` sets up both; afterwards you only use SignalRGB.

## Install

You need SignalRGB for Linux, Python 3 and access to `/dev/i2c-*`. No root.

```bash
git clone https://github.com/Zhen0dor/signalrgb-amd-gpu-linux.git
cd signalrgb-amd-gpu-linux
./install.sh
```

Restart SignalRGB. The card appears under **Devices**. Remove it again with `./uninstall.sh`.

The helper runs as a systemd user service, or as a desktop autostart entry if you have no systemd.
If your SignalRGB reads plugins from somewhere else, run `SIGNALRGB_PLUGIN_DIR=/path ./install.sh`.

## Supported cards

Tested only on the **RX 7800 XT GAMING OC 16G**. The helper also knows the other Gigabyte
RX 7600 / 7700 XT / 7900 GRE / XT / XTX boards from OpenRGB's list; they should work, but nobody has tried yet.
Please open an issue if you do.

## Troubleshooting

```bash
~/.local/bin/amdgpu-rgbd probe        # what was found? (doesn't change the lighting)
systemctl --user status amdgpu-rgbd   # is the helper running?
journalctl --user -u amdgpu-rgbd      # helper log
```

- **Permission denied / no `/dev/i2c-*`**: `install.sh` prints the commands (i2c group and `modprobe i2c-dev`).
- **Card found but not under Devices**: restart SignalRGB while the helper is running.
- **Close OpenRGB**, it would fight over the same controller.
- **"no RGB I2C bus found"** (kernels before 6.15 name it differently): `probe` lists the card's buses.
  Pick the one the card is on and put `AMDGPU_RGBD_BUS=<number>` into `~/.config/amdgpu-rgbd.conf`, then restart the helper.

Nothing is saved on the card, so it shows its default lighting until SignalRGB starts. The helper only
listens on `127.0.0.1` and only writes to a card whose IDs are in its table and that answered the
controller handshake. Writing to the wrong I2C device can do damage, so don't edit that table blindly.

## Credits and license

Protocol and board list from [OpenRGB](https://openrgb.org). This repo shares no code with the
original plugin. GPL-2.0-or-later, see `LICENSE`. Not affiliated with SignalRGB, Gigabyte or AMD.
