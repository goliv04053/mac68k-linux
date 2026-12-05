"""A Mac program in GNOME's application menu, like a program installed on
Linux: a .desktop file with the program's own icon (taken from its ICN#
while it runs) that boots the Mac with the same disks and opens the
program straight away, without the Finder.

Each shortcut has its own application id, io.github.goliv04053.Mac68kLinux.<Name>,
which is also the .desktop file's name: GNOME Shell then groups the
program's windows under its icon, apart from other Mac programs.

    ~/.local/share/applications/<id>.desktop
    ~/.local/share/mac68k/icons/<id>.png
"""

import os
import re
import sys

from . import settings
from .toolbox import icon_png

APP_ID = "io.github.goliv04053.Mac68kLinux"
PACKAGE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def slug(name):
    """The part of the application id for a program name: letters and
    digits only (D-Bus names allow no more)."""
    s = re.sub(r"[^A-Za-z0-9]+", "", name)
    if not s:
        s = "Programa"
    return s if not s[0].isdigit() else "P" + s


def app_id(name):
    return "%s.%s" % (APP_ID, slug(name))


def applications_dir():
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "applications")


def desktop_path(name):
    return os.path.join(applications_dir(), app_id(name) + ".desktop")


def _quote(arg):
    """One argument of an Exec line (Desktop Entry Specification)."""
    if re.fullmatch(r"[A-Za-z0-9_./:=+,@-]+", arg):
        return arg.replace("%", "%%")
    for ch in ("\\", '"', "`", "$"):
        arg = arg.replace(ch, "\\" + ch)
    return '"%s"' % arg.replace("%", "%%")


def _escape(value):
    """A string value of a key: no line breaks, backslashes escaped."""
    return value.replace("\\", "\\\\").replace("\n", " ").replace("\r", " ")


def create(name, disks, launch, icon=None, python=None, folders=()):
    """Writes the shortcut and returns the .desktop file's path. `disks` are
    image files, `folders` Linux folders inserted as disks, `launch` the Mac
    path of the program, `icon` its ICN#."""
    aid = app_id(name)
    icon_name = "computer-symbolic"
    if icon and len(icon) >= 256:
        icon_dir = os.path.join(settings.data_dir(), "icons")
        os.makedirs(icon_dir, exist_ok=True)
        icon_name = os.path.join(icon_dir, aid + ".png")
        icon_png(icon, icon_name)
    args = ["env", "PYTHONPATH=" + PACKAGE_ROOT, python or sys.executable, "-m", "mac68k", "boot"]
    for d in disks:
        args += ["--disco", os.path.abspath(d)]
    for d in folders:
        args += ["--pasta", os.path.abspath(d)]
    args += ["--abrir", launch, "--id", slug(name)]
    text = "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Name=" + _escape(name),
        "Comment=" + _escape("Programa do Mac clássico, no mac68k"),
        "Exec=" + " ".join(_quote(a) for a in args),
        "Icon=" + _escape(icon_name),
        "Terminal=false",
        "Categories=Utility;",
        "Keywords=Mac;68k;mac68k;",
        "StartupWMClass=" + aid,
        "X-Mac68k-Launch=" + _escape(launch),
        "",
    ])
    path = desktop_path(name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, 0o755)
    os.replace(tmp, path)
    return path


def remove(name):
    """Removes the shortcut and its icon; False if there was none."""
    aid = app_id(name)
    found = False
    for path in (desktop_path(name), os.path.join(settings.data_dir(), "icons", aid + ".png")):
        try:
            os.remove(path)
            found = True
        except FileNotFoundError:
            pass
    return found
