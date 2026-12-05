"""mac68k: programas do Mac clássico (68k) em janelas do GNOME.

Uso:
    python3 -m mac68k                     abre o mac68k: na primeira vez pede a ROM, depois liga direto
    python3 -m mac68k rom ARQUIVO...     diz qual Mac é a ROM e se está inteira
    python3 -m mac68k boot [ROM]          liga um Mac Classic com a ROM (sem ROM: a padrão)
    python3 -m mac68k boot ROM --png F    sem janela: roda alguns segundos e salva a tela em F
    python3 -m mac68k boot --disco IMG    insere imagens de disco (repita --disco); um disco de
                                          sistema dá boot no lugar do System da ROM
    python3 -m mac68k boot --disco ... --abrir "Disco:Pasta:Programa"
                                          abre o programa direto, sem o Finder; a janela
                                          fecha quando ele fecha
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
    b = sub.add_parser("boot", help="liga um Mac Classic com a ROM do usuário")
    b.add_argument("rom", nargs="?", help="arquivo da ROM; sem ele, a ROM padrão")
    b.add_argument("--escala", type=int, default=2, help="pixels do Linux por pixel do Mac (padrão 2)")
    b.add_argument("--png", help="não abre janela: salva a tela neste arquivo PNG")
    b.add_argument("--segundos", type=float, default=15, help="com --png: segundos de Mac a rodar (padrão 15)")
    b.add_argument("--disco", action="append", default=[], metavar="IMAGEM",
                   help="imagem de disco a inserir (pode repetir); as mudanças ficam só na memória")
    b.add_argument("--abrir", metavar="CAMINHO",
                   help='programa a abrir sem o Finder, caminho do Mac: "Disco:Pasta:Programa"')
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
    if a.cmd is None:
        from .screenui import run_app
        return run_app()
    if a.cmd == "boot":
        from .rom import Rom, RomError
        from . import settings
        if a.rom is None:
            r = settings.default_rom()
            if r is None:
                if a.png:
                    print("mac68k: ainda não há ROM padrão; abra o mac68k ou passe o arquivo", file=sys.stderr)
                    return 1
                from .screenui import run_app
                return run_app(max(1, a.escala), disks=a.disco, launch=a.abrir)
        else:
            try:
                r = Rom.load(a.rom)
            except (OSError, RomError) as e:
                print("mac68k: %s" % e, file=sys.stderr)
                return 1
        if not r.supported:
            print("mac68k: %s" % r.describe().replace("\n", "; "), file=sys.stderr)
            return 1
        for path in a.disco:
            from .disks import is_disk_image
            if not is_disk_image(path):
                print("mac68k: %s não é uma imagem de disco de Mac" % path, file=sys.stderr)
                return 1
        if a.abrir and ":" not in a.abrir:
            print('mac68k: --abrir precisa do caminho do Mac, como "Disco:Programa"', file=sys.stderr)
            return 1
        if a.png:
            from . import classic
            mac = classic.Classic(r, disks=a.disco, launch=a.abrir)
            mac.run(int(classic.CLOCK_HZ * a.segundos))
            mac.screen_png(a.png, max(1, a.escala))
            if mac.launch_state == "failed":
                print("mac68k: não deu para abrir %s (erro %d do Mac)" % (a.abrir, mac.launch_error), file=sys.stderr)
                return 1
            return 0
        from .screenui import run_app
        return run_app(max(1, a.escala), r, a.disco, a.abrir)
    if a.cmd == "demo":
        from .gtkui import run_program
        with open(a.programa, "rb") as f:
            return run_program(f.read(), max(1, a.escala))
    return 0


if __name__ == "__main__":
    sys.exit(main())
