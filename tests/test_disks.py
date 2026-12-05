"""Testes das imagens de disco (mac68k/disks.py).

Os volumes de teste são criados na hora com machfs (pip install machfs),
se houver; os que ligam o Mac precisam de MAC68K_ROM, como em
test_classic.py. Nenhuma imagem de disco da Apple entra no repositório.
"""

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mac68k import classic, disks, rom  # noqa: E402

try:
    import machfs
except ImportError:
    machfs = None

ROM_PATH = os.environ.get("MAC68K_ROM")


def hfs_volume(name, files=(), size=800 * 1024):
    v = machfs.Volume()
    v.name = name
    for fname, data in files:
        f = machfs.File()
        f.data, f.type, f.creator = data, b"TEXT", b"ttxt"
        v[fname] = f
    return v.write(size)


def fake_hfs(size=800 * 1024, header=b""):
    img = bytearray(size)
    img[1024:1026] = b"BD"
    img[1024 + 36:1024 + 42] = b"\x05Teste"
    return header + bytes(img)


class LayoutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def file(self, data):
        path = os.path.join(self.tmp.name, "disco.img")
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_raw_hfs_volume(self):
        img = fake_hfs()
        self.assertEqual(disks.layout(len(img), img[:2048]), (0, len(img)))
        d = disks.Drive(self.file(img))
        self.assertEqual((d.start, d.blocks, d.name, d.bootable), (0, 1600, "Teste", False))
        d.close()

    def test_diskcopy_image(self):
        header = bytearray(84)
        header[0:6] = b"\x05Teste"
        header[64:72] = struct.pack(">II", 819200, 19200)   # data, tags (12 per block)
        header[82:84] = b"\x01\x00"
        img = fake_hfs(header=bytes(header)) + bytes(19200)
        self.assertEqual(len(img), 838484)
        self.assertEqual(disks.layout(len(img), img[:2048]), (84, 819200))
        self.assertTrue(disks.is_disk_image(self.file(img)))
        d = disks.Drive(self.file(img))
        self.assertEqual(d.blocks, 1600)
        d.close()

    def test_not_a_disk(self):
        self.assertFalse(disks.is_disk_image(self.file(bytes(800 * 1024))))
        self.assertFalse(disks.is_disk_image(self.file(b"BD" * 10)))
        self.assertFalse(disks.is_disk_image(os.path.join(self.tmp.name, "nada.img")))

    def test_copy_on_write_keeps_the_file(self):
        path = self.file(fake_hfs())
        d = disks.Drive(path)
        self.assertTrue(d.writable)
        d.write(4096, b"\x55" * 1024)
        self.assertEqual(d.read(4096, 1536), b"\x55" * 1024 + bytes(512))
        d.close()
        with open(path, "rb") as f:
            self.assertEqual(f.read()[4096:5120], bytes(1024))

    def test_read_write_and_locked(self):
        path = self.file(fake_hfs())
        d = disks.Drive(path, "rw")
        d.write(512 * 10, b"\xAA" * 512)
        d.close()
        with open(path, "rb") as f:
            self.assertEqual(f.read()[5120:5632], b"\xAA" * 512)
        d = disks.Drive(path, "ro")
        self.assertFalse(d.writable)
        d.close()


@unittest.skipUnless(ROM_PATH, "defina MAC68K_ROM com a ROM do Mac Classic")
@unittest.skipUnless(machfs, "pip install machfs para criar volumes HFS de teste")
class MountTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rom = rom.Rom.load(ROM_PATH)
        if cls.rom.stored != 0xA49F9914:
            raise unittest.SkipTest("MAC68K_ROM não é a ROM do Mac Classic")
        cls.tmp = tempfile.TemporaryDirectory()
        cls.paths = []
        for name in ("Teste", "Outro"):
            path = os.path.join(cls.tmp.name, name + ".img")
            with open(path, "wb") as f:
                f.write(hfs_volume(name, [("Leia-me", b"Ol\x87 do Linux\r")]))
            cls.paths.append(path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def volumes(self, mac):
        m, names = mac.m, []
        vcb = m.r32(0x358)                              # VCBQHdr.qHead
        while vcb:
            names.append(bytes(m.rbytes(vcb + 45, m.r8(vcb + 44))).decode("mac_roman"))
            vcb = m.r32(vcb)
        return names

    def test_disk_is_mounted_and_one_inserted_later_too(self):
        with open(self.paths[0], "rb") as f:
            before = f.read()
        mac = classic.Classic(self.rom, clock=3000000000, disks=self.paths[:1])
        self.assertTrue(mac.rom_disk)                   # no System on it: the ROM's
        mac.run(classic.CLOCK_HZ * 12)
        self.assertEqual(self.volumes(mac)[-1:], ["Teste"])
        self.assertTrue(mac.insert_disk(self.paths[1]))
        mac.run(classic.CLOCK_HZ * 3)
        self.assertIn("Outro", self.volumes(mac))
        with open(self.paths[0], "rb") as f:
            self.assertEqual(f.read(), before)          # copy on write
        self.assertEqual(mac.unhandled, {})


if __name__ == "__main__":
    unittest.main()
