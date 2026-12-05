"""Testes do protótipo, sem GTK: o programa de teste 68k roda com o
Toolbox de teste e a ponte de janelas, e os eventos vêm do teste.

    python3 -m unittest discover -s tests
"""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mac68k import machine as M  # noqa: E402
from mac68k import rom, rootless, runner  # noqa: E402

DEMO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo", "demo.bin")


class FakeUI:
    def __init__(self):
        self.log = []

    def __getattr__(self, name):
        return lambda *a: self.log.append((name, a[0].title if a else None))


def black(win, m, v, h):
    return win.pixels(m)[v * win.w + h] == 0


class DemoTest(unittest.TestCase):
    def setUp(self):
        with open(DEMO, "rb") as f:
            self.ui = FakeUI()
            self.r = runner.Runner(f.read(), self.ui)
        self.assertTrue(self.r.run_until_idle(), self.r.error)
        self.b = self.r.bridge
        self.first = next(w for w in self.b.windows.values() if w.title == "Primeira")
        self.second = next(w for w in self.b.windows.values() if w.title == "Segunda")

    def test_windows_get_slots_and_own_bitmaps(self):
        self.assertEqual(self.ui.log[:2], [("create", "Primeira"), ("create", "Segunda")])
        a, b = self.first.content_rect, self.second.content_rect
        self.assertFalse(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3], "lotes se cobrem")
        self.assertEqual((self.first.h, self.first.w), (200, 280))     # o tamanho pedido
        self.assertEqual(self.first.wanted, (60, 40, 260, 320))        # a posição pedida fica como dica
        for w in (self.first, self.second):
            self.assertTrue(M.WINDOW_LO <= w.bitmap < M.WINDOW_HI)
        self.assertEqual(self.b.order[0], self.second)                 # a última criada fica na frente

    def test_program_draws_through_the_slot_mapping(self):
        w = self.first
        self.assertTrue(black(w, self.r.m, 8, 100))                    # moldura de cima, 8 pontos para dentro
        self.assertTrue(black(w, self.r.m, 100, 9))                    # moldura da esquerda
        self.assertTrue(black(w, self.r.m, 9, 9))                      # começo do X
        self.assertFalse(black(w, self.r.m, 3, 3))
        self.assertIn(("refresh", "Primeira"), self.ui.log)

    def test_click_in_front_window_paints_there(self):
        w = self.second
        self.assertFalse(black(w, self.r.m, 50, 60))
        self.b.mouse_down(w, 50, 60)
        self.b.mouse_up(w, 50, 60)
        self.r.run_until_idle()
        self.assertTrue(black(w, self.r.m, 50, 60))
        self.assertTrue(black(w, self.r.m, 46, 56))
        self.assertFalse(black(w, self.r.m, 45, 55))

    def test_click_in_back_window_brings_it_to_front(self):
        w = self.first
        self.b.mouse_down(w, 50, 60)
        self.b.mouse_up(w, 50, 60)
        self.r.run_until_idle()
        self.assertEqual(self.b.order[0], w)
        self.assertIn(("present", "Primeira"), self.ui.log)
        self.assertFalse(black(w, self.r.m, 50, 60))                   # o primeiro clique só ativa
        self.b.mouse_down(w, 50, 60)
        self.b.mouse_up(w, 50, 60)
        self.r.run_until_idle()
        self.assertTrue(black(w, self.r.m, 50, 60))

    def test_focus_from_linux_selects_the_mac_window(self):
        self.b.focused(self.first)
        self.r.run_until_idle()
        self.assertEqual(self.b.order[0], self.first)

    def test_close_button_goes_through_the_application(self):
        self.b.close_clicked(self.first)
        self.r.run_until_idle()
        self.assertIn(("destroy", "Primeira"), self.ui.log)
        self.assertNotIn(self.first.wptr, self.b.windows)
        self.b.close_clicked(self.second)
        self.assertFalse(self.r.run_until_idle())                      # a última fechada: o programa sai
        self.assertTrue(self.b.exited)
        self.assertIsNone(self.r.error)

    def test_command_q_quits(self):
        self.b.key(ord("q"), 0, rootless.cmdKey)
        self.assertFalse(self.r.run_until_idle())
        self.assertIn(("quit", None), self.ui.log)

    def test_plain_q_does_not_quit(self):
        self.b.key(ord("q"))
        self.assertTrue(self.r.run_until_idle())


class RomTest(unittest.TestCase):
    def make(self, version, size=512 << 10, damage=False):
        data = bytearray(size)
        data[8:10] = struct.pack(">H", version)
        for i in range(16, size, 97):
            data[i] = i & 0xFF
        end = 256 << 10 if version == 0x0276 else None
        data[0:4] = struct.pack(">I", rom.checksum(data, end))
        if damage:
            data[1000] ^= 1
        return rom.Rom(bytes(data))

    def test_classic_family_is_recognised_but_only_known_roms_boot(self):
        r = self.make(0x0276)
        self.assertTrue(r.intact)
        self.assertEqual(r.family, "classic")
        self.assertFalse(r.supported)                                  # not the Classic's checksum
        self.assertIn("ainda não suportada", r.describe())

    def test_classic_rom_disk_is_outside_the_checksum(self):
        data = bytearray(self.make(0x0276, 256 << 10).data) + bytes(range(256)) * 1024
        r = rom.Rom(bytes(data))
        self.assertEqual(len(r.data), 512 << 10)
        self.assertTrue(r.intact)

    def test_damaged_file_is_refused(self):
        r = self.make(0x0276, damage=True)
        self.assertFalse(r.intact)
        self.assertFalse(r.supported)
        self.assertIn("NÃO confere", r.describe())

    def test_other_families_are_recognised_but_not_supported_yet(self):
        r = self.make(0x0075, 128 << 10)
        self.assertEqual(r.family, "plus")
        self.assertFalse(r.supported)

    def test_wrong_size(self):
        with self.assertRaises(rom.RomError):
            rom.Rom(b"\0" * 1000)

    def test_rom_is_read_only_for_the_cpu(self):
        m = M.Machine()
        m.load_rom(self.make(0x0276))
        # MOVE.L #$12345678,$400010 ; then stop at a stub
        code = bytes.fromhex("23FC12345678""00400010" "4EF9" "%08X" % M.EXIT_STUB)
        m.wbytes(0x10000, code)
        m.sp = 0x8000
        m.pc = 0x10000
        why, where = m.run(1000)
        self.assertEqual((why, where), ("stub", M.EXIT_STUB))
        self.assertNotEqual(m.r32(0x400010), 0x12345678)

    def test_emul_op_stops_the_cpu(self):
        m = M.Machine()
        m.wbytes(0x10000, bytes.fromhex("7105" "4E71"))
        m.sp = 0x8000
        m.pc = 0x10000
        self.assertEqual(m.run(1000), ("emul", 0x7105))
        self.assertEqual(m.pc, 0x10002)


if __name__ == "__main__":
    unittest.main()
