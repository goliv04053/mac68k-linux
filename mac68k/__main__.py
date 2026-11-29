"""mac68k: programas do Mac clássico (68k) em janelas do GNOME.

Uso:
    python3 -m mac68k rom ARQUIVO...     diz qual Mac é a ROM e se está inteira
    python3 -m mac68k demo [--escala N]  protótipo: o programa de teste em janelas GTK
"""

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(os.path.dirname(HERE), "tests", "demo", "demo.bin")


def main(argv=None):
    p = argparse.ArgumentParser(prog="mac68k", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("rom", help="identifica arquivos de ROM")
    r.add_argument("arquivos", nargs="+")
    d = sub.add_parser("demo", help="roda o programa de teste do protótipo")
    d.add_argument("--escala", type=int, default=2, help="pixels do Linux por pixel do Mac (padrão 2)")
    d.add_argument("--programa", default=DEMO, help="código 68000 puro, carregado em 0x10000")
    a = p.parse_args(argv)

    if a.cmd == "rom":
        from .rom import Rom, RomError
        status = 0
        for path in a.arquivos:
            print("%s:" % path)
            try:
                print("  " + Rom.load(path).describe().replace("\n", "\n  "))
            except (OSError, RomError) as e:
                print("  " + str(e))
                status = 1
        return status
    if a.cmd == "demo":
        from .gtkui import run_program
        with open(a.programa, "rb") as f:
            return run_program(f.read(), max(1, a.escala))
    p.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
