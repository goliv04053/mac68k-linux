"""Testes dos atalhos no menu de aplicativos do GNOME (mac68k/shortcut.py)."""

import os
import shlex
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mac68k import shortcut  # noqa: E402


class ShortcutTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {"XDG_DATA_HOME": os.path.join(self.tmp.name, "data"),
               "XDG_CONFIG_HOME": os.path.join(self.tmp.name, "config")}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def entry(self, path):
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(lines[0], "[Desktop Entry]")
        return dict(line.split("=", 1) for line in lines[1:] if line)

    def test_names_become_application_ids(self):
        self.assertEqual(shortcut.app_id("HyperCard"), "io.github.goliv04053.Mac68kLinux.HyperCard")
        self.assertEqual(shortcut.slug("MacPaint 2.0"), "MacPaint20")
        self.assertEqual(shortcut.slug("4th Dimension"), "P4thDimension")
        self.assertEqual(shortcut.slug("???"), "Programa")

    def test_create_and_remove(self):
        disk = os.path.join(self.tmp.name, "HyperCard and Stacks $1.img")
        icon = bytes([0xFF] * 4 + [0] * 124) + bytes([0xFF] * 128)
        path = shortcut.create("HyperCard", ["sistema.img", disk], "HyperCard & Stacks:HyperCard",
                               icon, python="/usr/bin/python3")
        self.assertTrue(path.endswith("applications/io.github.goliv04053.Mac68kLinux.HyperCard.desktop"))
        e = self.entry(path)
        self.assertEqual((e["Type"], e["Name"]), ("Application", "HyperCard"))
        self.assertEqual(e["StartupWMClass"], shortcut.app_id("HyperCard"))
        with open(e["Icon"], "rb") as f:
            self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n")
        # the Exec line, as a launcher splits it (no %-codes here)
        args = shlex.split(e["Exec"].replace("\\$", "$"))
        self.assertEqual(args[:2], ["env", "PYTHONPATH=" + shortcut.PACKAGE_ROOT])
        self.assertEqual(args[2:6], ["/usr/bin/python3", "-m", "mac68k", "boot"])
        self.assertEqual(args[6:10], ["--disco", os.path.abspath("sistema.img"), "--disco", disk])
        self.assertEqual(args[10:], ["--abrir", "HyperCard & Stacks:HyperCard", "--id", "HyperCard"])
        self.assertTrue(shortcut.remove("HyperCard"))
        self.assertFalse(os.path.exists(path) or os.path.exists(e["Icon"]))
        self.assertFalse(shortcut.remove("HyperCard"))

    def test_without_icon_uses_a_generic_one(self):
        e = self.entry(shortcut.create("Teste", [], "Disco:Teste"))
        self.assertEqual(e["Icon"], "computer-symbolic")


if __name__ == "__main__":
    unittest.main()
