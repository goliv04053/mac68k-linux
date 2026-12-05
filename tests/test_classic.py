"""Testes do boot da ROM do Mac Classic.

Os que precisam da ROM só rodam com MAC68K_ROM apontando para a ROM do
Mac Classic (512 KB); a ROM nunca entra no repositório.

    MAC68K_ROM=~/roms/classic.rom python3 -m unittest discover -s tests
"""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mac68k import classic, rom, rsrcpatch  # noqa: E402
from mac68k.machine import Machine  # noqa: E402

ROM_PATH = os.environ.get("MAC68K_ROM")


def word(data, ofs):
    return struct.unpack_from(">H", data, ofs)[0]


class PatchTest(unittest.TestCase):
    def test_hardware_points_become_emul_ops(self):
        data, ofs = classic.patch_rom(bytes(512 << 10))
        self.assertEqual(word(data, 0xA2C0), classic.OP["CLKNOMEM"])
        self.assertEqual(word(data, 0x36CAA), classic.OP["INSTALL_DRIVERS"])
        self.assertEqual(word(data, 0x2BE8), classic.OP["IRQ"])
        self.assertEqual(word(data, 0x1A95C), classic.OP["INSTIME"])
        self.assertEqual(word(data, ofs["microseconds"]), classic.OP["MICROSECONDS"])
        self.assertEqual(word(data, ofs["debugutil"]), classic.OP["DEBUGUTIL"])
        so = classic.SONY_OFFSET
        self.assertEqual(data[so + 0x12:so + 0x18], b"\x05.Sony")
        self.assertEqual(data[so + 0x112:so + 0x118], b"\x05.Disk")
        self.assertEqual(len(data), 512 << 10)

    def test_system_time_manager_is_switched_off(self):
        m = Machine(stubs=False)
        res = 0x20000
        body = bytes(10) + bytes((0x30, 0x3C, 0x00, 0x58, 0xA2, 0x47)) + bytes(40)
        m.wbytes(res, body)
        what = rsrcpatch.check_load(m, rsrcpatch.fourcc("PTCH"), 630, res, len(body))
        self.assertIn("Time Manager", what)
        for k in (4, 14, 24):
            self.assertEqual(m.r16(res + 10 + k), rsrcpatch.NOP)
        self.assertIsNone(rsrcpatch.check_load(m, rsrcpatch.fourcc("CODE"), 1, res, len(body)))


@unittest.skipUnless(ROM_PATH, "defina MAC68K_ROM com a ROM do Mac Classic")
class BootTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rom = rom.Rom.load(ROM_PATH)
        if cls.rom.stored != 0xA49F9914:
            raise unittest.SkipTest("MAC68K_ROM não é a ROM do Mac Classic")

    def boot(self):
        mac = classic.Classic(self.rom, clock=3000000000)
        mac.run(classic.TICK_CYCLES * 60 * 12)
        return mac

    def white_byte(self, mac, v, h):
        """8 white pixels from (v, h): never true on the gray desktop."""
        return mac.screen()[v * classic.SCREEN_ROWBYTES + h // 8] == 0

    def black(self, mac, v, h):
        s = mac.screen()
        return bool(s[v * classic.SCREEN_ROWBYTES + h // 8] >> (7 - h % 8) & 1)

    def test_rom_disk_boots_to_the_finder(self):
        mac = self.boot()
        self.assertTrue(mac.started)
        self.assertEqual(mac.screen_base, classic.RAM_SIZE - 0x5900)
        self.assertGreater(mac.m.r32(0x16A), 300)                     # Ticks
        self.assertEqual(mac.unhandled, {})
        self.assertIn("PTCH 630", " ".join(w for _, w in mac.log))
        self.assertTrue(self.black(mac, 19, 300))                      # menu bar line
        self.assertEqual(mac.date_time() // 86400, 3000000012 // 86400)

    def test_double_click_opens_the_disk(self):
        mac = self.boot()
        t = classic.TICK_CYCLES
        self.assertFalse(self.white_byte(mac, 125, 96))
        for _ in range(2):
            mac.move_mouse(475, 45)
            mac.run(t * 3)
            mac.press_mouse(True)
            mac.run(t * 3)
            mac.press_mouse(False)
            mac.run(t * 3)
        mac.run(t * 120)
        self.assertTrue(self.white_byte(mac, 125, 96))                 # inside the window

    def test_command_n_makes_a_folder(self):
        mac = self.boot()
        t = classic.TICK_CYCLES
        for _ in range(2):
            mac.move_mouse(475, 45)
            mac.run(t * 3)
            mac.press_mouse(True)
            mac.run(t * 3)
            mac.press_mouse(False)
            mac.run(t * 3)
        mac.run(t * 120)
        before = mac.screen()
        mac.press_key(0x37, True)
        mac.press_key(0x2D, True)
        mac.run(t * 3)
        mac.press_key(0x2D, False)
        mac.press_key(0x37, False)
        mac.run(t * 120)
        self.assertNotEqual(before, mac.screen())


if __name__ == "__main__":
    unittest.main()
