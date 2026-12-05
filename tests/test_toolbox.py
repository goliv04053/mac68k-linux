"""Testes da leitura dos menus e janelas do Mac (mac68k/toolbox.py), com
estruturas montadas à mão na memória, como o Menu Manager as deixa."""

import os
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mac68k import toolbox  # noqa: E402
from mac68k.machine import Machine  # noqa: E402


def menu_info(menu_id, flags, title, items):
    """A MenuInfo record: id, width, height, MDEF handle, enable flags,
    title, then the items (name, icon, key, mark, style) and a 0."""
    data = struct.pack(">hhhII", menu_id, 0, 0, 0, flags) + bytes([len(title)]) + title
    for name, key, mark in items:
        data += bytes([len(name)]) + name + bytes([0, key, mark, 0])
    return data + b"\0"


class MenusTest(unittest.TestCase):
    def setUp(self):
        self.m = m = Machine(stubs=False)
        heap = 0x20000
        records = [
            (1, 0xFFFFFFFB, b"\x14", [(b"Sobre...", 0, 0), (b"-", 0, 0), (b"\0Chooser", 0, 0)]),
            (2, 0xFFFFFFFB, b"Arquivo", [(b"Abrir...", ord("O"), 0), (b"Fechar", 0, 0),
                                        (b"Ver tudo", 0, 0x12)]),
        ]
        entries = b""
        left = 10
        for menu_id, flags, title, items in records:
            mi, mh = heap, heap + 0x200
            m.wbytes(mi, menu_info(menu_id, flags, title, items))
            m.w32(mh, mi)
            entries += struct.pack(">Ih", mh, left)
            left += 40
            heap += 0x400
        menulist, mlh = 0x30000, 0x30100
        m.wbytes(menulist, struct.pack(">HHH", len(entries), left, 0) + entries)
        m.w32(mlh, menulist)
        m.w32(toolbox.MenuList, mlh)

    def test_menus_items_keys_marks_and_enabled(self):
        menus = toolbox.menus(self.m)
        self.assertEqual([(i, t) for i, t, _, _ in menus], [(1, ""), (2, "Arquivo")])
        apple = menus[0][3]
        self.assertEqual(apple[0], ("Sobre...", True, "", False))
        self.assertIsNone(apple[1])                       # divider
        self.assertEqual(apple[2][0], "Chooser")          # desk accessory: no leading NUL
        items = menus[1][3]
        self.assertEqual(items[0], ("Abrir...", True, "O", False))
        self.assertEqual(items[1], ("Fechar", False, "", False))   # bit 2 off
        self.assertEqual(items[2], ("Ver tudo", True, "", True))   # check mark
        self.assertEqual(toolbox.menu_left(self.m, 2), 50)
        self.assertIsNone(toolbox.menu_left(self.m, 9))

    def test_no_menu_bar_yet(self):
        self.m.w32(toolbox.MenuList, 0)
        self.assertEqual(toolbox.menus(self.m), [])


if __name__ == "__main__":
    unittest.main()
