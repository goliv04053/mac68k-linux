"""Testes da pasta do Linux como disco do Mac (mac68k/hfsfolder.py).

Precisam do machfs (pip install machfs). As mudanças "do Mac" são feitas
aqui reescrevendo a imagem com o machfs, como o Mac a deixaria; o teste que
liga o Mac precisa de MAC68K_ROM.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import machfs
except ImportError:
    machfs = None

from mac68k import classic, disks, rom  # noqa: E402

ROM_PATH = os.environ.get("MAC68K_ROM")


@unittest.skipIf(machfs is None, "precisa do machfs (pip install machfs)")
class FolderDiskTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = os.path.join(self.tmp.name, "Documentos")
        os.makedirs(os.path.join(self.folder, "Sub"))
        with open(os.path.join(self.folder, "Nota.txt"), "w", encoding="utf-8") as f:
            f.write("Olá do Linux\nsegunda linha\n")
        with open(os.path.join(self.folder, "Sub", "dados.bin"), "wb") as f:
            f.write(b"\x00\x01\x02")
        self.old_cache = os.environ.get("XDG_CACHE_HOME")
        os.environ["XDG_CACHE_HOME"] = os.path.join(self.tmp.name, "cache")
        from mac68k.hfsfolder import FolderDisk
        self.fd = FolderDisk(self.folder)

    def tearDown(self):
        if self.old_cache is None:
            os.environ.pop("XDG_CACHE_HOME", None)
        else:
            os.environ["XDG_CACHE_HOME"] = self.old_cache
        self.tmp.cleanup()

    def volume(self):
        v = machfs.Volume()
        with open(self.fd.image, "rb") as f:
            v.read(f.read())
        return v

    def mac_writes(self, v):
        """Puts the volume back in the image, as the Mac would have."""
        size = os.path.getsize(self.fd.image)
        with open(self.fd.image, "wb") as f:
            f.write(v.write(size=size, desktopdb=False, bootable=False))
        self.fd.wrote(10.0)

    def native(self, *p):
        return os.path.join(self.folder, *p)

    def test_the_folder_becomes_an_hfs_volume(self):
        v = self.volume()
        d = disks.Drive(self.fd.image, "ro")
        self.assertEqual(d.name, "Documentos")        # machfs does not read it back
        d.close()
        nota = v["Nota.txt"]
        self.assertEqual((bytes(nota.type), bytes(nota.creator)), (b"TEXT", b"ttxt"))
        self.assertEqual(bytes(nota.data), "Olá do Linux\rsegunda linha\r".encode("mac_roman"))
        self.assertEqual(bytes(v["Sub"]["dados.bin"].data), b"\x00\x01\x02")
        self.assertGreaterEqual(os.path.getsize(self.fd.image), 8 << 20)

    def test_nothing_happens_until_the_mac_has_been_quiet(self):
        v = self.volume()
        f = machfs.File()
        f.data = b"x"
        v["Novo"] = f
        self.mac_writes(v)
        self.fd.maybe_sync(11.0)
        self.assertFalse(os.path.exists(self.native("Novo")))
        self.fd.maybe_sync(12.5)
        self.assertTrue(os.path.exists(self.native("Novo")))
        self.assertFalse(self.fd.dirty)

    def test_mac_changes_go_back_to_the_folder(self):
        v = self.volume()
        v["Nota.txt"].data = "Mudou no Mac\r".encode("mac_roman")
        app = machfs.File()
        app.data, app.type, app.creator = b"\x4e\x75", b"APPL", b"TEST"
        app.rsrc = bytes(256)           # an empty resource map is fine for the test
        v["Sub"]["Programa"] = app
        copy = machfs.File()
        copy.data, copy.type, copy.creator = b"abc\r", b"TEXT", b"ttxt"
        v["Copy of Nota.txt"] = copy
        del v["Sub"]["dados.bin"]
        v["Pasta nova"] = machfs.Folder()
        self.mac_writes(v)
        self.assertTrue(self.fd.sync())

        with open(self.native("Nota.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "Mudou no Mac\n")
        self.assertFalse(os.path.exists(self.native("Nota.txt.idump")))      # .txt says it
        with open(self.native("Sub", "Programa"), "rb") as f:
            self.assertEqual(f.read(), b"\x4e\x75")
        with open(self.native("Sub", "Programa.idump"), "rb") as f:
            self.assertEqual(f.read(), b"APPLTEST")
        self.assertFalse(os.path.exists(self.native("Copy of Nota.txt.idump")))
        self.assertFalse(os.path.exists(self.native("Sub", "dados.bin")))
        self.assertTrue(os.path.isdir(self.native("Pasta nova")))

    def test_a_folder_deleted_on_the_mac_goes_if_empty(self):
        v = self.volume()
        del v["Sub"]
        self.mac_writes(v)
        self.assertTrue(self.fd.sync())
        self.assertFalse(os.path.exists(self.native("Sub")))

    def test_invisible_files_stay_on_the_mac(self):
        v = self.volume()
        desk = machfs.File()
        desk.data, desk.flags = b"desktop", 0x4000
        v["Desktop"] = desk
        self.mac_writes(v)
        self.assertTrue(self.fd.sync())
        self.assertFalse(os.path.exists(self.native("Desktop")))

    def test_a_half_written_volume_is_tried_again_later(self):
        with open(self.fd.image, "r+b") as f:
            f.seek(1024)
            f.write(b"XX")                  # no MDB signature: not readable now
        self.fd.wrote(1.0)
        self.assertFalse(self.fd.sync())
        self.assertTrue(self.fd.dirty)


@unittest.skipIf(machfs is None, "precisa do machfs (pip install machfs)")
@unittest.skipUnless(ROM_PATH, "defina MAC68K_ROM com a ROM do Mac Classic")
class FolderMountTest(unittest.TestCase):
    def test_the_folder_is_mounted_and_inserted_later_too(self):
        r = rom.Rom.load(ROM_PATH)
        if r.stored != 0xA49F9914:
            self.skipTest("MAC68K_ROM não é a ROM do Mac Classic")
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["XDG_CACHE_HOME"] = os.path.join(tmp, "cache")
            try:
                for name in ("Linux", "Outra"):
                    os.makedirs(os.path.join(tmp, name))
                    with open(os.path.join(tmp, name, "Leia-me.txt"), "w") as f:
                        f.write("oi\n")
                mac = classic.Classic(r, clock=3000000000, folders=[os.path.join(tmp, "Linux")])
                mac.run(classic.CLOCK_HZ * 12)
                self.assertIn("Linux", mac.volumes())
                self.assertTrue(mac.insert_folder(os.path.join(tmp, "Outra")))
                mac.run(classic.CLOCK_HZ * 3)
                self.assertIn("Outra", mac.volumes())
                mac.sync_folders()
                self.assertEqual(sorted(os.listdir(os.path.join(tmp, "Linux"))), ["Leia-me.txt"])
                self.assertEqual(mac.unhandled, {})
            finally:
                os.environ.pop("XDG_CACHE_HOME", None)


if __name__ == "__main__":
    unittest.main()
