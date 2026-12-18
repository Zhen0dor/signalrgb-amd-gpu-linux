# SPDX-License-Identifier: GPL-2.0-or-later
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "daemon"))
import amdgpu_rgbd as d  # noqa: E402


class FakeBus:
    def __init__(self, reply=b"\xab\x10\x52\x03", fail=False):
        self.writes, self.reply, self.fail = [], reply, fail

    def write(self, addr, data):
        if self.fail:
            raise OSError(5, "I/O error")
        self.writes.append((addr, bytes(data)))

    def read(self, addr, n):
        return self.reply[:n]


RED, GREEN, BLUE, WHITE, BLACK = (255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255), (0, 0, 0)


class Fusion2Test(unittest.TestCase):
    def setUp(self):
        self.bus = FakeBus()
        self.c = d.Fusion2(self.bus, 0x62)

    def sent(self):
        return [w[1] for w in self.bus.writes]

    def test_first_static_frame(self):
        self.c.apply(d.MODE_STATIC, 0, [RED, GREEN, BLUE, WHITE, BLACK])
        s = self.sent()
        self.assertEqual(s[:5], [bytes([0x88, 1, 0, 0x63, 0, z, 0, 0]) for z in range(1, 6)])
        self.assertIn(bytes([0xB0, 1, 255, 0, 0, 0, 255, 0]), s)
        self.assertIn(bytes([0xB1, 1, 0, 0, 255, 0, 0, 0]), s)
        self.assertIn(bytes([0x40, 255, 255, 255, 4, 0, 0, 0]), s)
        self.assertIn(bytes([0x40, 0, 0, 0, 5, 0, 0, 0]), s)
        self.assertTrue(all(len(p) == 8 for p in s))
        self.assertTrue(all(w[0] == 0x62 for w in self.bus.writes))

    def test_only_changes_are_sent(self):
        self.c.apply(d.MODE_STATIC, 0, [RED] * 5)
        self.bus.writes.clear()
        self.c.apply(d.MODE_STATIC, 0, [RED] * 5)
        self.assertEqual(self.sent(), [])
        self.c.apply(d.MODE_STATIC, 0, [RED, RED, RED, RED, BLUE])
        self.assertEqual(self.sent(), [bytes([0x40, 0, 0, 255, 5, 0, 0, 0])])

    def test_mode_change_resends_everything(self):
        self.c.apply(d.MODE_STATIC, 0, [RED] * 5)
        self.bus.writes.clear()
        self.c.apply(d.MODE_BREATHING, 2, [RED] * 5)
        self.assertEqual(self.sent()[0], bytes([0x88, 2, 2, 0x63, 0, 1, 0, 0]))
        self.assertEqual(len(self.sent()), 5 + 4)

    def test_rainbow_sends_no_colors(self):
        self.c.apply(d.MODE_RAINBOW, 2, [BLACK] * 5)
        self.assertEqual(len(self.sent()), 5)

    def test_failure_clears_cache_and_raises(self):
        self.c.apply(d.MODE_STATIC, 0, [RED] * 5)
        self.bus.fail = True
        with self.assertRaises(OSError):
            self.c.apply(d.MODE_STATIC, 0, [BLUE] * 5)
        self.assertIsNone(self.c.mode)
        self.bus.fail = False
        self.bus.writes.clear()
        self.c.apply(d.MODE_STATIC, 0, [BLUE] * 5)
        self.assertEqual(len(self.sent()), 5 + 4)

    def test_never_sends_save_command(self):
        for mode in (1, 2, 3, 7):
            self.c.apply(mode, 1, [RED] * 5)
        self.assertFalse(any(p[0] == 0xAA for p in self.sent()))


class ProbeTest(unittest.TestCase):
    def test_real_controller(self):
        ok, _ = d.probe_controller(FakeBus(b"\xab\x10\x52\x03"), 0x62)
        self.assertTrue(ok)

    def test_zero_reply_rejected(self):
        self.assertFalse(d.probe_controller(FakeBus(b"\x00\x00\x00\x00"), 0x62)[0])

    def test_echo_bus_rejected(self):
        self.assertFalse(d.probe_controller(FakeBus(b"\xab\xab\xab\xab"), 0x62)[0])

    def test_write_error_rejected(self):
        self.assertFalse(d.probe_controller(FakeBus(fail=True), 0x62)[0])


class Cards:
    @staticmethod
    def make(n=1):
        out = []
        for i in range(n):
            info = d.GpuInfo("0000:0%d:00.0" % i, 0x747E, 0x2413, 0x62, "Test", [(7, d.RGB_BUS_NAMES[0])], [])
            out.append(d.Card(i, info, "/dev/i2c-7", d.Fusion2(FakeBus(), 0x62)))
        return out


class PacketTest(unittest.TestCase):
    def setUp(self):
        self.cards = Cards.make(2)

    def run_packet(self, data):
        action = d.parse_packet(bytes(data), self.cards)
        if action:
            action()
        return action

    def test_static(self):
        payload = [10, 20, 30] * 5
        self.assertTrue(self.run_packet([0xA5, 1, 1, 1] + payload))
        self.assertEqual(self.cards[1].want, (d.MODE_STATIC, 0, ((10, 20, 30),) * 5))
        self.assertIsNone(self.cards[0].want)

    def test_effect(self):
        self.assertTrue(self.run_packet([0xA5, 1, 2, 0, 7, 5, 1, 2, 3]))
        self.assertEqual(self.cards[0].want, (7, 5, ((1, 2, 3),) * 5))

    def test_off(self):
        self.run_packet([0xA5, 1, 1, 0] + [9] * 15)
        self.assertTrue(self.run_packet([0xA5, 1, 3, 0]))
        self.assertEqual(self.cards[0].want[2], d.BLACK)

    def test_rejects_garbage(self):
        bad = [
            b"", b"\x00", b"hello world",
            bytes([0x00, 1, 1, 0] + [1] * 15),       # bad magic
            bytes([0xA5, 9, 1, 0] + [1] * 15),       # bad version
            bytes([0xA5, 1, 1, 2] + [1] * 15),       # no such card
            bytes([0xA5, 1, 1, 0] + [1] * 14),       # short payload
            bytes([0xA5, 1, 1, 0] + [1] * 16),       # long payload
            bytes([0xA5, 1, 2, 0, 1, 0, 1, 1, 1]),   # static is not an effect mode
            bytes([0xA5, 1, 2, 0, 3, 6, 1, 1, 1]),   # speed too high
            bytes([0xA5, 1, 9, 0]),                  # unknown command
        ]
        for data in bad:
            self.assertIsNone(d.parse_packet(data, self.cards), data)

    def test_discovery_reply(self):
        replies = d.discovery_replies(self.cards)
        self.assertEqual(len(replies), 2)
        first = json.loads(replies[0])
        self.assertEqual((first["gpu"], first["zones"], first["service"]), (0, 5, "amdgpu-rgbd"))
        self.assertNotEqual(json.loads(replies[0])["id"], json.loads(replies[1])["id"])


class CardFlushTest(unittest.TestCase):
    def test_rate_limit_and_refresh(self):
        card = Cards.make()[0]
        card.flush(99.0)
        self.assertEqual(len(card.controller.bus.writes), 0)         # silent until asked
        card.set_static([BLUE] * 5)
        card.flush(100.0)
        writes = len(card.controller.bus.writes)
        self.assertGreater(writes, 0)
        card.flush(100.001)
        self.assertEqual(len(card.controller.bus.writes), writes)   # nothing to do
        card.set_static([RED] * 5)
        card.flush(100.01)                                           # too soon
        self.assertEqual(len(card.controller.bus.writes), writes)
        card.flush(100.1)
        self.assertGreater(len(card.controller.bus.writes), writes)
        n = len(card.controller.bus.writes)
        card.flush(111.0)                                            # periodic refresh
        self.assertGreater(len(card.controller.bus.writes), n)

    def test_backoff_after_failure(self):
        card = Cards.make()[0]
        card.controller.bus.fail = True
        card.set_static([RED] * 5)
        card.flush(100.0)
        self.assertEqual(card.failures, 1)
        card.flush(100.05)                                           # still backing off
        self.assertEqual(card.failures, 1)
        card.controller.bus.fail = False
        card.flush(200.0)
        self.assertEqual(card.failures, 0)
        self.assertFalse(card.dirty)


class SysfsTest(unittest.TestCase):
    def build(self, root, pci, vendor, device, sub_v, sub_d, buses):
        p = os.path.join(root, "bus/pci/devices", pci)
        os.makedirs(p)
        for name, value in (("vendor", vendor), ("device", device), ("subsystem_vendor", sub_v), ("subsystem_device", sub_d)):
            with open(os.path.join(p, name), "w") as f:
                f.write("0x%04x\n" % value)
        for number, name in buses:
            os.makedirs(os.path.join(p, "i2c-%d" % number))
            with open(os.path.join(p, "i2c-%d" % number, "name"), "w") as f:
                f.write(name + "\n")

    def test_finds_only_supported_board_and_oem_bus(self):
        with tempfile.TemporaryDirectory() as root:
            self.build(root, "0000:03:00.0", 0x1002, 0x747E, 0x1458, 0x2413,
                       [(1, "AMDGPU SMU 0"), (3, "AMDGPU DM i2c hw bus 0"), (7, "AMDGPU DM i2c OEM bus"), (8, "AMDGPU DM aux hw bus 1")])
            self.build(root, "0000:13:00.0", 0x1002, 0x164E, 0x1462, 0x7E26, [(10, "AMDGPU DM i2c hw bus 0")])
            self.build(root, "0000:05:00.0", 0x1002, 0x747E, 0x1002, 0x2413, [])  # not Gigabyte
            gpus = d.find_gpus(root)
            self.assertEqual(len(gpus), 1)
            self.assertEqual(gpus[0].name, "Gigabyte RX 7800 XT GAMING OC 16G")
            self.assertEqual(gpus[0].address, 0x62)
            self.assertEqual(gpus[0].buses, [(7, "AMDGPU DM i2c OEM bus")])
            self.assertEqual(len(gpus[0].all_buses), 4)

    def test_forced_bus_must_belong_to_the_card(self):
        with tempfile.TemporaryDirectory() as root:
            self.build(root, "0000:03:00.0", 0x1002, 0x747E, 0x1458, 0x2413, [(3, "AMDGPU DM i2c hw bus 0")])
            _, problems = d.open_cards(root, root, force=99)
            self.assertIn("not an adapter", problems[0])
            _, problems = d.open_cards(root, root, force=None)       # no OEM bus, nothing forced
            self.assertIn("no RGB I2C bus", problems[0])
            _, problems = d.open_cards(root, root, force=3)          # allowed, but /dev node is missing here
            self.assertIn("cannot open", problems[0])

    def test_board_table_is_consistent(self):
        for (dev, sub), (addr, name) in d.BOARDS.items():
            self.assertTrue(0 < addr < 0x78, name)
            self.assertTrue(name.startswith("Gigabyte"), name)


if __name__ == "__main__":
    unittest.main()
