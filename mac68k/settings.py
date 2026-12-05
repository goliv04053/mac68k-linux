"""The default ROM: chosen once, when the user first opens mac68k.

The user drops (or picks) the ROM of a Mac they own; mac68k checks it and
keeps a private copy in its data folder, so the next launches boot
straight away even if the original file moves. The copy never leaves the
user's computer and is never part of mac68k itself.

    ~/.local/share/mac68k/roms/<checksum>.rom   the copy (XDG_DATA_HOME)
    ~/.config/mac68k/config.json                {"rom": "<checksum>.rom"} (XDG_CONFIG_HOME)

A ZIP of ROMs works too (ROM collections are usually shared that way): the
best ROM inside that this version can boot is used.
"""

import json
import os
import tempfile
import zipfile

from .rom import Rom, RomError, SIZES


def _xdg(var, fallback):
    base = os.environ.get(var) or os.path.join(os.path.expanduser("~"), fallback)
    return os.path.join(base, "mac68k")


def data_dir():
    return _xdg("XDG_DATA_HOME", os.path.join(".local", "share"))


def config_dir():
    return _xdg("XDG_CONFIG_HOME", ".config")


def _config_path():
    return os.path.join(config_dir(), "config.json")


def _read_config():
    try:
        with open(_config_path(), encoding="utf-8") as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_atomic(path, data, mode=0o600):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _write_config(cfg):
    _write_atomic(_config_path(), json.dumps(cfg, indent=2).encode("utf-8") + b"\n", 0o644)


def roms_in(path):
    """The intact 68k ROMs in a file: the file itself, or each one inside a ZIP."""
    if zipfile.is_zipfile(path):
        found = []
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.is_dir() or info.file_size not in SIZES:
                    continue
                try:
                    r = Rom(z.read(info), "%s:%s" % (path, info.filename))
                except (RomError, OSError, zipfile.BadZipFile):
                    continue
                if r.intact and r.family:
                    found.append(r)
        return found
    if os.path.getsize(path) not in SIZES:
        raise RomError("este arquivo não é uma ROM de Mac 68k (tamanho %d bytes)" % os.path.getsize(path))
    return [Rom.load(path)]


def install_rom(path):
    """Checks the ROM in `path` (a ROM file or a ZIP of ROMs), keeps a copy
    and makes it the default. Returns the Rom. Raises RomError with a
    message for the user when nothing in it can be used."""
    try:
        roms = roms_in(path)
    except OSError as e:
        raise RomError("não consegui ler o arquivo: %s" % (e.strerror or e))
    if not roms:
        raise RomError("não achei nenhuma ROM de Mac 68k neste arquivo")
    usable = [r for r in roms if r.supported]
    if not usable:
        r = roms[0]
        if not r.intact:
            raise RomError("a ROM está incompleta ou danificada (a soma de verificação não confere)")
        name = r.model or r.family_name or "esta ROM"
        raise RomError("%s ainda não é suportada; por enquanto só a ROM do Mac Classic" % name)
    r = usable[0]
    name = "%08X.rom" % r.stored
    _write_atomic(os.path.join(data_dir(), "roms", name), r.data)
    cfg = _read_config()
    cfg["rom"] = name
    _write_config(cfg)
    r.path = os.path.join(data_dir(), "roms", name)
    return r


def default_rom():
    """The default ROM, or None when there is none (or it no longer checks out)."""
    name = _read_config().get("rom")
    if not isinstance(name, str) or os.sep in name or not name.endswith(".rom"):
        return None
    try:
        r = Rom.load(os.path.join(data_dir(), "roms", name))
    except (OSError, RomError):
        return None
    return r if r.supported else None


def forget_rom():
    """Forgets the default ROM and deletes mac68k's copy of it."""
    cfg = _read_config()
    name = cfg.pop("rom", None)
    _write_config(cfg)
    if isinstance(name, str) and os.sep not in name and name.endswith(".rom"):
        try:
            os.unlink(os.path.join(data_dir(), "roms", name))
        except OSError:
            pass
