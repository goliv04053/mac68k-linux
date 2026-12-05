"""mac68k: programas do Mac clássico (68k) em janelas do GNOME.

Uso:
    python3 -m mac68k                     abre o mac68k: na primeira vez pede a ROM, depois liga direto
    python3 -m mac68k rom ARQUIVO...     diz qual Mac é a ROM e se está inteira
    python3 -m mac68k boot [ROM]          liga um Mac Classic com a ROM (sem ROM: a padrão)
    python3 -m mac68k boot ROM --png F    sem janela: roda alguns segundos e salva a tela em F
    python3 -m mac68k boot --disco IMG    insere imagens de disco (repita --disco); um disco de
                                          sistema dá boot no lugar do System da ROM
    python3 -m mac68k boot --pasta DIR    uma pasta do Linux como disco do Mac (repita --pasta); o
                                          que o Mac grava nela volta para a pasta
    python3 -m mac68k boot --disco ... --abrir "Disco:Pasta:Programa"
                                          abre o programa direto, sem o Finder; a janela
                                          fecha quando ele fecha
    python3 -m mac68k atalho --disco ... --abrir "Disco:Programa"
                                          põe o programa no menu de aplicativos do GNOME,
                                          com o ícone dele (--remover tira)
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
    b.add_argument("--pasta", action="append", default=[], metavar="PASTA",
                   help="pasta do Linux a inserir como disco (pode repetir); as mudanças voltam para a pasta")
    b.add_argument("--abrir", metavar="CAMINHO",
                   help='programa a abrir sem o Finder, caminho do Mac: "Disco:Pasta:Programa"')
    b.add_argument("--id", help=argparse.SUPPRESS)       # the shortcut's application id
    t = sub.add_parser("atalho", help="cria um atalho do programa no menu de aplicativos do GNOME")
    t.add_argument("--disco", action="append", default=[], metavar="IMAGEM", help="imagem de disco (pode repetir)")
    t.add_argument("--pasta", action="append", default=[], metavar="PASTA", help="pasta do Linux como disco (pode repetir)")
    t.add_argument("--abrir", required=True, metavar="CAMINHO", help='o programa: "Disco:Pasta:Programa"')
    t.add_argument("--nome", help="nome no menu (padrão: o do programa)")
    t.add_argument("--remover", action="store_true", help="remove o atalho")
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
    if a.cmd == "atalho":
        return make_shortcut(a)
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
                return run_app(max(1, a.escala), disks=a.disco, launch=a.abrir, app_id=app_id(a),
                               folders=a.pasta)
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
        if not check_folders(a.pasta):
            return 1
        if a.png:
            from . import classic
            mac = classic.Classic(r, disks=a.disco, launch=a.abrir, folders=a.pasta)
            mac.run(int(classic.CLOCK_HZ * a.segundos))
            mac.sync_folders()
            mac.screen_png(a.png, max(1, a.escala))
            if mac.launch_state == "failed":
                print("mac68k: não deu para abrir %s (erro %d do Mac)" % (a.abrir, mac.launch_error), file=sys.stderr)
                return 1
            return 0
        from .screenui import run_app
        return run_app(max(1, a.escala), r, a.disco, a.abrir, app_id(a), a.pasta)
    if a.cmd == "demo":
        from .gtkui import run_program
        with open(a.programa, "rb") as f:
            return run_program(f.read(), max(1, a.escala))
    return 0


def check_folders(folders):
    """The --pasta folders exist, and machfs is there to build their disks."""
    for path in folders:
        if not os.path.isdir(path):
            print("mac68k: %s não é uma pasta" % path, file=sys.stderr)
            return False
    if folders:
        from .hfsfolder import _machfs
        try:
            _machfs()
        except RuntimeError as e:
            print("mac68k: %s" % e, file=sys.stderr)
            return False
    return True


def app_id(a):
    if not a.id:
        return None
    from .shortcut import app_id as make_id
    return make_id(a.id)


def make_shortcut(a):
    """Boots the Mac without a window just long enough to open the program
    and take its icon, then writes the shortcut."""
    from . import classic, settings, shortcut
    from .disks import is_disk_image
    name = a.nome or a.abrir.rpartition(":")[2]
    if a.remover:
        if shortcut.remove(name):
            print("atalho de %s removido" % name)
            return 0
        print("mac68k: não há atalho de %s" % name, file=sys.stderr)
        return 1
    if ":" not in a.abrir:
        print('mac68k: --abrir precisa do caminho do Mac, como "Disco:Programa"', file=sys.stderr)
        return 1
    for path in a.disco:
        if not is_disk_image(path):
            print("mac68k: %s não é uma imagem de disco de Mac" % path, file=sys.stderr)
            return 1
    if not check_folders(a.pasta):
        return 1
    r = settings.default_rom()
    if r is None:
        print("mac68k: ainda não há ROM padrão; abra o mac68k primeiro", file=sys.stderr)
        return 1
    print("ligando o Mac para abrir %s e pegar o ícone…" % name)
    mac = classic.Classic(r, disks=a.disco, launch=a.abrir, folders=a.pasta)
    for _ in range(60):
        mac.run(classic.CLOCK_HZ)
        if mac.app_icon is not None or mac.launch_state == "failed":
            break
    if mac.launch_state == "failed":
        print("mac68k: não deu para abrir %s (erro %d do Mac)" % (a.abrir, mac.launch_error), file=sys.stderr)
        return 1
    mac.sync_folders()
    path = shortcut.create(name, a.disco, a.abrir, mac.app_icon, folders=a.pasta)
    print("pronto: %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
