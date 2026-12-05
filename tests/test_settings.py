"""A ROM padrão: escolhida uma vez, guardada numa cópia local."""

import io
import os
import struct
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mac68k import rom, settings  # noqa: E402


def make_rom(version=0x0276, size=512 << 10):
    data = bytearray(size)
    data[8:10] = struct.pack(">H", version)
    for i in range(16, size, 89):
        data[i] = i & 0xFF
    end = 256 << 10 if version == 0x0276 and size == 512 << 10 else None
    data[0:4] = struct.pack(">I", rom.checksum(data, end))
    return bytes(data)


CLASSIC = make_rom()                    # stands in for the Classic ROM: made bootable in setUp
CLASSIC_SUM = struct.unpack(">I", CLASSIC[:4])[0]


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {k: os.environ.get(k) for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME")}
        os.environ["XDG_DATA_HOME"] = os.path.join(self.tmp.name, "data")
        os.environ["XDG_CONFIG_HOME"] = os.path.join(self.tmp.name, "config")
        self.saved = rom.BOOTABLE
        rom.BOOTABLE = {CLASSIC_SUM}

    def tearDown(self):
        rom.BOOTABLE = self.saved
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()

    def file(self, name, data):
        p = os.path.join(self.tmp.name, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_no_default_at_first(self):
        self.assertIsNone(settings.default_rom())

    def test_install_keeps_a_copy_and_makes_it_default(self):
        p = self.file("classic.rom", CLASSIC)
        r = settings.install_rom(p)
        self.assertEqual(r.stored, CLASSIC_SUM)
        os.unlink(p)                                                   # the original may go away
        d = settings.default_rom()
        self.assertIsNotNone(d)
        self.assertEqual(d.stored, CLASSIC_SUM)
        self.assertTrue(d.path.startswith(os.environ["XDG_DATA_HOME"]))
        self.assertEqual(os.stat(d.path).st_mode & 0o777, 0o600)

    def test_zip_of_roms_picks_the_bootable_one(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("Plus.ROM", make_rom(0x0075, 128 << 10))
            z.writestr("leia-me.txt", b"oi")
            z.writestr("pasta/Classic.rom", CLASSIC)
        r = settings.install_rom(self.file("roms.zip", buf.getvalue()))
        self.assertEqual(r.stored, CLASSIC_SUM)

    def test_unsupported_and_damaged_roms_are_refused(self):
        with self.assertRaisesRegex(rom.RomError, "ainda não é suportada"):
            settings.install_rom(self.file("plus.rom", make_rom(0x0075, 128 << 10)))
        bad = bytearray(CLASSIC)
        bad[100] ^= 1
        with self.assertRaisesRegex(rom.RomError, "danificada"):
            settings.install_rom(self.file("bad.rom", bytes(bad)))
        with self.assertRaisesRegex(rom.RomError, "não é uma ROM"):
            settings.install_rom(self.file("foto.jpg", b"x" * 1000))
        self.assertIsNone(settings.default_rom())

    def test_forget(self):
        settings.install_rom(self.file("c.rom", CLASSIC))
        settings.forget_rom()
        self.assertIsNone(settings.default_rom())
        self.assertEqual(os.listdir(os.path.join(os.environ["XDG_DATA_HOME"], "mac68k", "roms")), [])


if __name__ == "__main__":
    unittest.main()
