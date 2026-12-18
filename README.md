# SignalRGB for Gigabyte Radeon RX 7000 on Linux

Control the RGB lighting of a Gigabyte Radeon RX 7000 series card from **SignalRGB for Linux**,
with canvas sync, zone mapping and the card's own Rainbow / Breathing / Wave effects.

This is a Linux port of [noobsphaire/SignalRGB-rx-7000-Series](https://github.com/noobsphaire/SignalRGB-rx-7000-Series),
which only works on Windows.

## Why two parts?

SignalRGB for Linux only hands the motherboard's SMBus to its plugins, never a graphics card's
I2C bus, so a plain plugin file cannot reach the card. This project has two small pieces:

| Piece | What it does |
| --- | --- |
| `plugin/Gigabyte_RX_7000_Series_Linux.js` | A SignalRGB plugin. Shows the card as a device and sends it colors. |
| `daemon/amdgpu_rgbd.py` | A tiny background helper (Python, standard library only). Talks to the card over `/dev/i2c-N`. |

They talk over UDP on `127.0.0.1:47890`. The helper starts with your login, so after the one-time
install you only ever use SignalRGB.

## Install

Requirements: SignalRGB for Linux, Python 3, systemd, and access to `/dev/i2c-*`
(SignalRGB's own udev rules already give the `i2c` group that; you need to be in it).

```bash
git clone https://github.com/Zhen0dor/signalrgb-amd-gpu-linux.git
cd signalrgb-amd-gpu-linux
./install.sh
```

Then quit SignalRGB completely and start it again. The card appears under **Devices** as
"Gigabyte Radeon RX 7000 Series (Linux)". No root needed.

To remove everything: `./uninstall.sh`.

## Supported cards

Board IDs and I2C addresses come from [OpenRGB](https://openrgb.org)'s Gigabyte RGB Fusion 2 detector.

| Card | Tested |
| --- | --- |
| RX 7800 XT GAMING OC 16G | yes, on real hardware |
| RX 7700 XT GAMING OC 12G | no |
| RX 7900 GRE / XT / XTX GAMING OC | no |
| AORUS RX 7900 XTX ELITE 24G | no |
| RX 7600 / 7600 XT GAMING OC | no |

The helper checks the card's PCI IDs and the controller's answer before it writes anything.
If you try an untested card, please open an issue and say whether it worked.

## Troubleshooting

```bash
amdgpu-rgbd probe                      # which card/bus was found? (changes no lighting)
amdgpu-rgbd set 255 0 0                # test: all zones red (stop the service first)
systemctl --user status amdgpu-rgbd    # is the helper running?
journalctl --user -u amdgpu-rgbd -f    # helper log
```

- **"Permission denied" on `/dev/i2c-N`**: add yourself to the `i2c` group (or install SignalRGB's udev rules) and log in again.
- **No `/dev/i2c-*` at all**: `sudo modprobe i2c-dev`, and make it permanent with `echo i2c-dev | sudo tee /etc/modules-load.d/i2c-dev.conf`.
- **Card found but not under Devices**: restart SignalRGB after the helper is running.
- **Close OpenRGB** while using this; two programs writing to the card's controller will fight.

## Notes

- Nothing is saved to the card's memory. After a reboot the card shows its default lighting until SignalRGB starts.
- When SignalRGB quits, the card's lighting is turned off.
- The helper only listens on `127.0.0.1`, and it only writes to the one address and bus
  that match a board in its table and answered the controller handshake. I2C writes to the wrong
  device can do damage, so please don't edit the board table unless you know the card.
- Needs a kernel that names the RGB bus `AMDGPU DM i2c OEM bus` (Linux 6.15 or newer).

## Credits and license

- Original Windows plugin: [noobsphaire](https://github.com/noobsphaire/SignalRGB-rx-7000-Series). This repository
  shares no code with it; it is an independent implementation of the same protocol.
- Protocol and board table: [OpenRGB](https://openrgb.org) (GPL-2.0-or-later).

Licensed under GPL-2.0-or-later, see `LICENSE`. Not affiliated with SignalRGB, Gigabyte or AMD.
