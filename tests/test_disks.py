"""Testes das imagens de disco (mac68k/disks.py) e de abrir um programa
sem o Finder.

Os volumes de teste são criados na hora com machfs (pip install machfs),
se houver; os que ligam o Mac precisam de MAC68K_ROM, como em
test_classic.py. Nenhuma imagem de disco da Apple entra no repositório:
o teste do HyperCard só roda com MAC68K_SISTEMA (o disco "System Tools"
do System 6.0.7) e MAC68K_HYPERCARD (o disquete "HyperCard & Stacks" do
HyperCard 1.2.5). Com o 6.0.5 o HyperCard abre, mas ao sair fica esperando
o Sound Manager, que ainda não tem som por trás. O teste do System 7 usa
MAC68K_SISTEMA7, o CD do System 7.5.3 (imagem com mapa de partições).
"""

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mac68k import classic, disks, rom, toolbox  # noqa: E402

try:
    import machfs
except ImportError:
    machfs = None

ROM_PATH = os.environ.get("MAC68K_ROM")
SYSTEM_DISK = os.environ.get("MAC68K_SISTEMA")
HYPERCARD_DISK = os.environ.get("MAC68K_HYPERCARD")
SYSTEM7_DISK = os.environ.get("MAC68K_SISTEMA7")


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

    def test_partitioned_disk(self):
        # hard disk and CD-ROM images: driver descriptor, partition map, and
        # the volume in the first Apple_HFS partition
        img = bytearray(512 * 70)
        img[0:2] = b"ER"
        for i, (start, count, ptype) in enumerate(((1, 3, b"Apple_partition_map"),
                                                    (4, 2, b"Apple_Driver43"),
                                                    (70, 1600, b"Apple_HFS")), 1):
            e = 512 * i
            img[e:e + 2] = b"PM"
            struct.pack_into(">III", img, e + 4, 3, start, count)
            img[e + 48:e + 48 + len(ptype)] = ptype
        img += fake_hfs()
        path = self.file(bytes(img))
        self.assertTrue(disks.is_disk_image(path))
        d = disks.Drive(path)
        self.assertEqual((d.start, d.blocks, d.name), (70 * 512, 1600, "Teste"))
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

    def test_disk_is_mounted_and_one_inserted_later_too(self):
        with open(self.paths[0], "rb") as f:
            before = f.read()
        mac = classic.Classic(self.rom, clock=3000000000, disks=self.paths[:1])
        self.assertTrue(mac.rom_disk)                   # no System on it: the ROM's
        mac.run(classic.CLOCK_HZ * 12)
        self.assertEqual(mac.volumes()[-1:], ["Teste"])
        self.assertTrue(mac.insert_disk(self.paths[1]))
        mac.run(classic.CLOCK_HZ * 3)
        self.assertIn("Outro", mac.volumes())
        with open(self.paths[0], "rb") as f:
            self.assertEqual(f.read(), before)          # copy on write
        self.assertEqual(mac.unhandled, {})

    def test_launch_checks_the_application_first(self):
        # a failed _Launch stops the Mac with a system alert: mac68k asks
        # the File Manager first and leaves the Finder running
        for path, err in (("Teste:Nada", -43), ("Teste:Leia-me", -192)):
            mac = classic.Classic(self.rom, clock=3000000000, disks=self.paths[:1], launch=path)
            mac.run(classic.CLOCK_HZ * 14)
            self.assertEqual((mac.launch_state, mac.launch_error), ("failed", err))
            self.assertEqual(mac.app_name, "Finder")


class LaunchStubTest(unittest.TestCase):
    def test_stub_calls_launch_with_the_program_name(self):
        data = classic.Classic._launch_stub(bytes(512 << 10), "Disco:Pasta:Programa")
        so = classic.LAUNCH_STUB
        self.assertEqual(struct.unpack_from(">5H", data, so),
                         (classic.OP["LAUNCH_CHECK"], 0x4A80, 0x6704, 0xA9F2, classic.OP["LAUNCH_FAILED"]))
        self.assertEqual(struct.unpack_from(">H", data, so + 10)[0], classic.JMP)
        self.assertEqual(struct.unpack_from(">I", data, classic.LAUNCH_PB)[0],
                         classic.ROM_BASE + classic.LAUNCH_NAME)
        self.assertEqual(data[classic.LAUNCH_NAME:classic.LAUNCH_NAME + 9], b"\x08Programa")
        with self.assertRaises(classic.BootError):
            classic.Classic._launch_stub(bytes(512 << 10), "SemDisco")


@unittest.skipUnless(ROM_PATH and SYSTEM_DISK and HYPERCARD_DISK,
                     "defina MAC68K_ROM, MAC68K_SISTEMA e MAC68K_HYPERCARD")
class HyperCardTest(unittest.TestCase):
    def test_hypercard_opens_without_the_finder_and_quits(self):
        mac = classic.Classic(rom.Rom.load(ROM_PATH), clock=3000000000,
                              disks=[SYSTEM_DISK, HYPERCARD_DISK], launch="HyperCard & Stacks:HyperCard")
        self.assertFalse(mac.rom_disk)
        mac.run(classic.CLOCK_HZ * 20)                  # boot, then the Home stack
        self.assertEqual((mac.launch_state, mac.app_name), ("launched", "HyperCard"))
        self.assertEqual(len(mac.app_icon), 256)        # its ICN#, for the GNOME shortcut
        titles = [t for _, t, _, _ in toolbox.menus(mac.m)]
        self.assertEqual(titles, ["\uf8ff", "File", "Edit", "Go", "Tools"])
        windows = len(toolbox.windows(mac.m))
        self.assertTrue(mac.choose_menu(4, 3))          # Go > Help: asks where Help is
        mac.run(classic.CLOCK_HZ * 4)
        self.assertIsNone(mac.menu_choice)
        self.assertEqual(len(toolbox.windows(mac.m)), windows + 1)
        for code, down in ((0x37, True), (0x2F, True), (0x2F, False), (0x37, False)):
            mac.press_key(code, down)                   # Command-period: Cancel
            mac.run(classic.TICK_CYCLES * 3)
        mac.run(classic.CLOCK_HZ * 2)
        self.assertEqual(len(toolbox.windows(mac.m)), windows)
        T = classic.TICK_CYCLES
        mac.press_key(0x37, True)                       # Command-Q
        mac.run(T * 2)
        mac.press_key(0x0C, True)
        mac.run(T * 2)
        mac.press_key(0x0C, False)
        mac.press_key(0x37, False)
        mac.run(classic.CLOCK_HZ * 5)
        self.assertTrue(mac.app_quit)



@unittest.skipUnless(ROM_PATH and SYSTEM7_DISK, "defina MAC68K_ROM e MAC68K_SISTEMA7 (CD do System 7.5.3)")
class System7Test(unittest.TestCase):
    def test_system_7_5_reaches_the_finder_with_the_file_system_manager(self):
        r = rom.Rom.load(ROM_PATH)
        mac = classic.Classic(r, clock=3000000000, disks=[SYSTEM7_DISK])
        mac.run(classic.CLOCK_HZ * 30)
        self.assertEqual(mac.app_name, "Finder")
        self.assertEqual(mac.volumes()[:1], ["System 7.5 Version 7.5.3"])
        g = classic.Regs()
        g.d[0] = struct.unpack(">I", b"fsm ")[0]
        mac.execute68k_trap(0xA1AD, g)                  # Gestalt
        self.assertEqual(g.d[0], 0)
        self.assertGreaterEqual(g.a[0], 0x120)          # FSM 1.2, what extfs needs
        self.assertEqual(mac.unhandled, {})


if __name__ == "__main__":
    unittest.main()
