#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""amdgpu-rgbd: lighting helper for Gigabyte Radeon RX 7000 cards on Linux.

SignalRGB for Linux does not hand a graphics card's I2C bus to its plugins, so
a plugin cannot talk to the RGB controller directly. This helper does the I2C
part. The SignalRGB plugin in ../plugin finds it over UDP on localhost and
sends it colors. Only the Python standard library is used.

Protocol knowledge (board table, Fusion 2 packets) comes from the OpenRGB
project (GPL-2.0-or-later), https://openrgb.org.

Commands:
  run     serve SignalRGB (default)
  probe   list supported cards and check their controller (no lighting change)
  set R G B   set a static color on every zone (for testing)
  off     turn the lighting off
"""
import argparse
import ctypes
import fcntl
import json
import logging
import os
import select
import signal
import socket
import sys
import time

VERSION = "0.1.0"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 47890

AMD_VENDOR = 0x1002
GIGABYTE_VENDOR = 0x1458

# (GPU device id, board/subsystem id) -> (I2C address, name)
BOARDS = {
    (0x7480, 0x240B): (0x55, "Gigabyte RX 7600 GAMING OC 8G"),
    (0x7480, 0x242B): (0x55, "Gigabyte RX 7600 GAMING OC 8G"),
    (0x7480, 0x2418): (0x55, "Gigabyte RX 7600 XT GAMING OC 16G"),
    (0x747E, 0x2414): (0x62, "Gigabyte RX 7700 XT GAMING OC 12G"),
    (0x747E, 0x2413): (0x62, "Gigabyte RX 7800 XT GAMING OC 16G"),
    (0x744C, 0x2410): (0x62, "Gigabyte RX 7900 GRE GAMING OC 16G"),
    (0x744C, 0x240C): (0x62, "Gigabyte RX 7900 XT GAMING OC 20G"),
    (0x744C, 0x240E): (0x62, "Gigabyte RX 7900 XTX GAMING OC 24G"),
    (0x744C, 0x240D): (0x71, "Gigabyte AORUS RX 7900 XTX ELITE 24G"),
}

# The amdgpu driver names the I2C bus that carries the RGB controller like this
# (kernel 6.15 and newer, then older GPUs). The display (DDC) buses are never used.
RGB_BUS_NAMES = ("AMDGPU DM i2c OEM bus", "AMDGPU i2c bit bus OEM 0x97")

ZONES = 5
MODE_STATIC, MODE_BREATHING, MODE_RAINBOW, MODE_WAVE = 1, 2, 3, 7
EFFECT_MODES = (MODE_BREATHING, MODE_RAINBOW, MODE_WAVE)
BRIGHTNESS_MAX = 0x63

# Wire protocol between the SignalRGB plugin and this helper (UDP, localhost).
DISCOVER = b"AMDGPU-RGB-DISCOVER"
MAGIC = 0xA5
PROTO = 1
CMD_STATIC, CMD_EFFECT, CMD_OFF = 1, 2, 3

I2C_RDWR = 0x0707
I2C_M_RD = 0x0001

log = logging.getLogger("amdgpu-rgbd")


class _Msg(ctypes.Structure):
    _fields_ = [("addr", ctypes.c_uint16), ("flags", ctypes.c_uint16),
                ("len", ctypes.c_uint16), ("buf", ctypes.c_void_p)]


class _RdWr(ctypes.Structure):
    _fields_ = [("msgs", ctypes.POINTER(_Msg)), ("nmsgs", ctypes.c_uint32)]


class I2CBus:
    """A /dev/i2c-N device. Plain I2C transfers, as OpenRGB does them."""

    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDWR)

    def _xfer(self, addr, flags, buf, n):
        msg = _Msg(addr, flags, n, ctypes.cast(buf, ctypes.c_void_p))
        rdwr = _RdWr(ctypes.pointer(msg), 1)
        fcntl.ioctl(self.fd, I2C_RDWR, rdwr)

    def write(self, addr, data):
        data = bytes(data)
        buf = ctypes.create_string_buffer(data, len(data))
        self._xfer(addr, 0, buf, len(data))

    def read(self, addr, n):
        buf = ctypes.create_string_buffer(n)
        self._xfer(addr, I2C_M_RD, buf, n)
        return bytes(buf.raw[:n])

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def _read_text(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def _read_hex(path):
    text = _read_text(path)
    try:
        return int(text, 16) if text else None
    except ValueError:
        return None


class GpuInfo:
    def __init__(self, pci, device, subsystem, address, name, buses, all_buses):
        self.pci = pci
        self.device = device
        self.subsystem = subsystem
        self.address = address
        self.name = name
        self.buses = buses          # candidate RGB buses: [(number, name)]
        self.all_buses = all_buses  # every I2C adapter of the card (diagnostics)


def find_gpus(sysfs="/sys"):
    """Supported Gigabyte Radeon cards, from sysfs. Reads only."""
    base = os.path.join(sysfs, "bus/pci/devices")
    found = []
    try:
        devices = sorted(os.listdir(base))
    except OSError:
        return found
    for pci in devices:
        d = os.path.join(base, pci)
        if _read_hex(d + "/vendor") != AMD_VENDOR:
            continue
        if _read_hex(d + "/subsystem_vendor") != GIGABYTE_VENDOR:
            continue
        device = _read_hex(d + "/device")
        subsystem = _read_hex(d + "/subsystem_device")
        board = BOARDS.get((device, subsystem))
        if not board:
            continue
        all_buses = []
        for entry in os.listdir(d):
            if entry.startswith("i2c-") and entry[4:].isdigit():
                all_buses.append((int(entry[4:]), _read_text(os.path.join(d, entry, "name")) or ""))
        all_buses.sort()
        buses = [b for b in all_buses if b[1] in RGB_BUS_NAMES]
        found.append(GpuInfo(pci, device, subsystem, board[0], board[1], buses, all_buses))
    return found


def probe_controller(bus, address):
    """Ask the Fusion 2 controller who it is. True only for a real answer."""
    try:
        bus.write(address, [0xAB, 0, 0, 0, 0, 0, 0, 0])
        reply = bus.read(address, 4)
    except OSError:
        return False, b""
    if len(reply) != 4 or reply[0] != 0xAB:
        return False, reply
    if reply[1] == reply[2] == reply[3] == 0xAB:
        return False, reply  # a bus that echoes our byte back is not a controller
    return True, reply


class Fusion2:
    """Gigabyte RGB Fusion 2 controller. Keeps what it last sent and writes only changes."""

    def __init__(self, bus, address):
        self.bus = bus
        self.address = address
        self.reset_cache()

    def reset_cache(self):
        self.mode = None
        self.speed = None
        self.colors = None

    def _send(self, packet):
        self.bus.write(self.address, bytes(packet))

    def apply(self, mode, speed, colors):
        """colors: ZONES (r, g, b) tuples. Raises OSError when the bus fails."""
        try:
            if (mode, speed) != (self.mode, self.speed):
                self.reset_cache()
                for zone in range(1, ZONES + 1):
                    self._send([0x88, mode, speed, BRIGHTNESS_MAX, 0, zone, 0, 0])
                self.mode, self.speed = mode, speed
            if mode == MODE_RAINBOW:
                return
            old = self.colors or [None] * ZONES
            if colors[0] != old[0] or colors[1] != old[1]:
                self._send([0xB0, mode, *colors[0], *colors[1]])
            if colors[2] != old[2]:
                self._send([0xB1, mode, *colors[2], 0, 0, 0])
            for i in (3, 4):
                if colors[i] != old[i]:
                    self._send([0x40, *colors[i], i + 1, 0, 0, 0])
            self.colors = list(colors)
        except OSError:
            self.reset_cache()
            raise


BLACK = ((0, 0, 0),) * ZONES


class Card:
    """One supported card: its bus, controller and the lighting we want on it."""

    REFRESH = 10.0     # resend everything this often, in case the card forgot
    MIN_GAP = 0.025    # at most 40 writes a second

    def __init__(self, index, info, bus_path, controller):
        self.index = index
        self.info = info
        self.bus_path = bus_path
        self.controller = controller
        self.want = None        # nothing is written until a client asks for something
        self.dirty = False
        self.last_write = 0.0
        self.failures = 0
        self.retry_at = 0.0

    def set_static(self, colors):
        self.want = (MODE_STATIC, 0, tuple(colors))
        self.dirty = True

    def set_effect(self, mode, speed, color):
        self.want = (mode, speed, (tuple(color),) * ZONES)
        self.dirty = True

    def flush(self, now):
        if self.want is None or now < self.retry_at:
            return
        if not self.dirty and now - self.last_write < self.REFRESH:
            return
        if now - self.last_write < self.MIN_GAP:
            return
        if not self.dirty:
            self.controller.reset_cache()
        mode, speed, colors = self.want
        try:
            self.controller.apply(mode, speed, colors)
        except OSError as exc:
            self.failures += 1
            self.retry_at = now + min(5.0, 0.2 * 2 ** min(self.failures, 5))
            if self.failures == 1:
                log.warning("%s: I2C write failed (%s); retrying", self.info.name, exc)
            return
        if self.failures:
            log.info("%s: lighting recovered after %d failed write(s)", self.info.name, self.failures)
        self.failures = 0
        self.dirty = False
        self.last_write = now


def forced_bus():
    """Bus number from AMDGPU_RGBD_BUS, for kernels that name the RGB bus differently."""
    value = os.environ.get("AMDGPU_RGBD_BUS", "").strip()
    return int(value) if value.isdigit() else None


def open_cards(sysfs="/sys", dev="/dev", force=None):
    """Open every supported card whose controller answers. Returns (cards, problems)."""
    cards, problems = [], []
    force = forced_bus() if force is None else force
    for info in find_gpus(sysfs):
        buses = info.buses
        if force is not None:
            buses = [b for b in info.all_buses if b[0] == force]
            if not buses:
                problems.append("%s: i2c-%d (AMDGPU_RGBD_BUS) is not an adapter of this card" % (info.name, force))
                continue
        if not buses:
            names = ", ".join("i2c-%d '%s'" % b for b in info.all_buses) or "none"
            problems.append("%s (%s): no RGB I2C bus found (adapters: %s). "
                            "Older kernels name it differently: pick the right one from the list and set "
                            "AMDGPU_RGBD_BUS=<number> (see README)." % (info.name, info.pci, names))
            continue
        for number, bus_name in buses:
            path = "%s/i2c-%d" % (dev, number)
            try:
                bus = I2CBus(path)
            except OSError as exc:
                hint = ""
                if isinstance(exc, PermissionError):
                    hint = " (add yourself to the 'i2c' group or install SignalRGB's udev rules)"
                elif isinstance(exc, FileNotFoundError):
                    hint = " (is the i2c-dev kernel module loaded? try: sudo modprobe i2c-dev)"
                problems.append("%s: cannot open %s: %s%s" % (info.name, path, exc.strerror, hint))
                continue
            ok, reply = probe_controller(bus, info.address)
            if ok:
                log.info("%s on %s (%s): controller 0x%02X answered %s",
                         info.name, path, bus_name, info.address, reply.hex())
                cards.append(Card(len(cards), info, path, Fusion2(bus, info.address)))
                break
            bus.close()
            problems.append("%s: no Fusion 2 controller at 0x%02X on %s (%s), reply %s"
                            % (info.name, info.address, path, bus_name, reply.hex() or "none"))
    return cards, problems


def parse_packet(data, cards):
    """Validate one datagram. Returns a callable that applies it, or None."""
    if len(data) < 4 or data[0] != MAGIC or data[1] != PROTO:
        return None
    cmd, gpu, payload = data[2], data[3], data[4:]
    if gpu >= len(cards):
        return None
    card = cards[gpu]
    if cmd == CMD_STATIC and len(payload) == 3 * ZONES:
        colors = [tuple(payload[i * 3:i * 3 + 3]) for i in range(ZONES)]
        return lambda: card.set_static(colors)
    if cmd == CMD_EFFECT and len(payload) == 5:
        mode, speed = payload[0], payload[1]
        if mode in EFFECT_MODES and speed <= 5:
            return lambda: card.set_effect(mode, speed, tuple(payload[2:5]))
        return None
    if cmd == CMD_OFF and not payload:
        return lambda: card.set_static(BLACK)
    return None


def discovery_replies(cards):
    out = []
    for card in cards:
        out.append(json.dumps({
            "service": "amdgpu-rgbd", "version": VERSION, "proto": PROTO,
            "gpu": card.index, "id": "amdgpu-rgb-" + card.info.pci,
            "name": card.info.name, "zones": ZONES,
        }).encode())
    return out


def serve(host, port, sysfs="/sys", dev="/dev", stop=None):
    cards, problems = open_cards(sysfs, dev)
    for problem in problems:
        log.warning(problem)
    if not cards:
        log.error("no usable card found; run '%s probe' for details", os.path.basename(sys.argv[0]))
        return 2
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
    except OSError as exc:
        log.error("cannot listen on %s:%d: %s (is another amdgpu-rgbd already running?)", host, port, exc.strerror)
        return 2
    sock.setblocking(False)
    log.info("listening on %s:%d for %d card(s)", host, port, len(cards))
    stop = stop or {"now": False}
    while not stop["now"]:
        timeout = 0.5 if not any(c.dirty for c in cards) else 0.01
        ready, _, _ = select.select([sock], [], [], timeout)
        while ready:
            try:
                data, addr = sock.recvfrom(512)
            except BlockingIOError:
                break
            if data.startswith(DISCOVER):
                log.debug("discovery request from %s:%d", *addr)
                for reply in discovery_replies(cards):
                    sock.sendto(reply, addr)
            else:
                action = parse_packet(data, cards)
                if action:
                    action()
                else:
                    log.debug("ignored %d-byte packet from %s:%d: %r", len(data), addr[0], addr[1], data[:120])
            ready, _, _ = select.select([sock], [], [], 0)
        now = time.monotonic()
        for card in cards:
            card.flush(now)
    log.info("stopping")
    return 0


def cmd_probe(args):
    gpus = find_gpus()
    if not gpus:
        print("No supported Gigabyte Radeon RX 7000 card found.")
        print("Cards seen (vendor:device sub-vendor:sub-device):")
        base = "/sys/bus/pci/devices"
        for pci in sorted(os.listdir(base)):
            if _read_hex("%s/%s/vendor" % (base, pci)) == AMD_VENDOR and (_read_hex("%s/%s/class" % (base, pci)) or 0) >> 16 == 3:
                print("  %s  %04x:%04x  %04x:%04x" % (
                    pci, AMD_VENDOR, _read_hex("%s/%s/device" % (base, pci)) or 0,
                    _read_hex("%s/%s/subsystem_vendor" % (base, pci)) or 0,
                    _read_hex("%s/%s/subsystem_device" % (base, pci)) or 0))
        return 1
    status = 0
    for info in gpus:
        print("%s  [%s]  %04x:%04x / %04x:%04x  controller address 0x%02X" % (
            info.name, info.pci, AMD_VENDOR, info.device, GIGABYTE_VENDOR, info.subsystem, info.address))
        for number, name in info.all_buses:
            mark = "  <- RGB bus" if (number, name) in info.buses else ""
            print("    i2c-%d  %s%s" % (number, name, mark))
    cards, problems = open_cards()
    for problem in problems:
        print("PROBLEM:", problem)
        status = 1
    for card in cards:
        print("OK: %s answers on %s" % (card.info.name, card.bus_path))
    return status if not cards else 0


def _with_card(args, action):
    cards, problems = open_cards()
    for problem in problems:
        print("PROBLEM:", problem, file=sys.stderr)
    if not cards:
        return 1
    for card in cards:
        action(card)
        card.flush(time.monotonic() + 1)
        if card.failures:
            print("write failed", file=sys.stderr)
            return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="amdgpu-rgbd", description=__doc__.split("\n\n")[0])
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="cmd")
    run = sub.add_parser("run", help="serve SignalRGB (default)")
    run.add_argument("--host", default=DEFAULT_HOST)
    run.add_argument("--port", type=int, default=DEFAULT_PORT)
    sub.add_parser("probe", help="list supported cards and check their controller")
    setc = sub.add_parser("set", help="set a static color on every zone")
    for name in "rgb":
        setc.add_argument(name, type=int, choices=range(256), metavar=name.upper())
    sub.add_parser("off", help="turn the lighting off")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(levelname)s %(message)s")
    cmd = args.cmd or "run"
    if cmd == "probe":
        return cmd_probe(args)
    if cmd == "set":
        return _with_card(args, lambda c: c.set_static([(args.r, args.g, args.b)] * ZONES))
    if cmd == "off":
        return _with_card(args, lambda c: c.set_static(BLACK))
    host = getattr(args, "host", DEFAULT_HOST)
    port = getattr(args, "port", DEFAULT_PORT)
    stop = {"now": False}
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.update(now=True))
    return serve(host, port, stop=stop)


if __name__ == "__main__":
    sys.exit(main())
