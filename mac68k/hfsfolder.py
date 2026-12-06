"""A Linux folder as a Mac disk, for the System 6 Mac: an HFS volume built
from the folder when the disk is inserted, whose changes go back to the
folder a moment after the Mac stops writing.

System 6 has no documented way to plug in a live foreign file system
(Basilisk II's extfs needs the File System Manager of System 7), so the Mac
gets a real HFS disk and mac68k keeps the two in step:

- inserting: the folder is read into a fresh HFS image in
  ~/.cache/mac68k/pastas/ (machfs, MIT, by Elliot Nunn);
- while the Mac runs: two seconds after its last write to the disk, the
  image is read back and every file the Mac created, changed or deleted is
  written to the folder; reading a volume the Mac is halfway through
  updating fails, and is simply tried again later;
- changes made on the Linux side show up when the disk is inserted again;
- a file deleted on the Mac goes to the GNOME Trash.

Mac things Linux files don't have use machfs's conventions, so the folder
can also be read by its tools: a file's type and creator go in
"name.idump", its resource fork as Rez text in "name.rdump". TEXT files
are UTF-8 with Linux line ends on the Linux side. Files the Mac marks
invisible (the Finder's "Desktop" file) stay on the Mac side only.
"""

import hashlib
import os
import time

from .classic import MAC_EPOCH

TEXT_TYPES = (b"TEXT", b"ttro")
INVISIBLE = 0x4000
QUIET_SECONDS = 2


def _machfs():
    try:
        import machfs
        from macresources import make_rez_code, parse_file
    except ImportError as e:
        raise RuntimeError("a pasta do Linux como disco precisa do machfs: pip install --user machfs") from e
    return machfs, make_rez_code, parse_file


def cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "mac68k", "pastas")


def volume_name(folder):
    name = os.path.basename(os.path.abspath(folder)) or "Linux"
    name = name.replace(":", "-")
    try:
        name.encode("mac_roman")
    except UnicodeEncodeError:
        name = name.encode("mac_roman", "replace").decode("mac_roman")
    return name[:27]


def _digest(f):
    h = hashlib.sha1()
    for part in (bytes(f.data), bytes(f.rsrc), bytes(f.type), bytes(f.creator)):
        h.update(len(part).to_bytes(4, "big"))
        h.update(part)
    return h.digest()


class FolderDisk:
    """The HFS image of `folder`, and the way back."""

    def __init__(self, folder, size=None):
        machfs, _, _ = _machfs()
        self.folder = os.path.abspath(folder)
        if not os.path.isdir(self.folder):
            raise NotADirectoryError(self.folder)
        vol = machfs.Volume()
        now = int(time.time()) + MAC_EPOCH
        vol.read_folder(self.folder, date=now)
        for _, obj in vol.iter_paths():
            if isinstance(obj, machfs.File) and bytes(obj.type) == b"????":
                _guess_type(obj, _)
        vol.name = volume_name(self.folder)
        used = sum(len(f.data) + len(f.rsrc) for _, f in vol.iter_paths() if isinstance(f, machfs.File))
        if size is None:
            size = max(8 << 20, used * 2 + (4 << 20))
        size = min((size + 0xFFFF) & ~0xFFFF, 2000 << 20)
        image = vol.write(size=size, desktopdb=True, bootable=False)
        os.makedirs(cache_dir(), exist_ok=True)
        key = hashlib.sha1(self.folder.encode()).hexdigest()[:16]
        self.image = os.path.join(cache_dir(), key + ".img")
        with open(self.image, "wb") as f:
            f.write(image)
        self.known = self._state(vol)        # what the folder holds now, Mac side
        self.known_dirs = self._dirs(vol)
        self.dirty = False
        self.last_write = 0.0
        self.synced = 0                       # files written or deleted so far

    def _state(self, vol):
        machfs, _, _ = _machfs()
        state = {}
        for p, obj in vol.iter_paths():
            if isinstance(obj, machfs.File) and not obj.flags & INVISIBLE and obj.aliastarget is None:
                state[p] = _digest(obj)
        return state

    def _dirs(self, vol):
        machfs, _, _ = _machfs()
        return {p for p, obj in vol.iter_paths() if isinstance(obj, machfs.Folder)}

    def wrote(self, now):
        """The Mac wrote to the disk (`now` in seconds of Mac time)."""
        self.dirty = True
        self.last_write = now

    def maybe_sync(self, now):
        """Syncs if the Mac has been quiet on this disk for a while."""
        if self.dirty and now - self.last_write >= QUIET_SECONDS:
            self.sync()

    def sync(self):
        """Writes the Mac's changes to the folder. False if the volume
        could not be read now (the Mac is in the middle of updating it)."""
        machfs, make_rez_code, parse_file = _machfs()
        with open(self.image, "rb") as f:
            data = f.read()
        vol = machfs.Volume()
        try:
            vol.read(data)
        except Exception:                     # noqa: BLE001 - any inconsistency: later
            return False
        state = self._state(vol)
        for p, digest in state.items():
            if self.known.get(p) == digest:
                continue
            self._write(p, vol[p], make_rez_code, parse_file)
        for p in self.known.keys() - state.keys():
            self._delete(p)
        dirs = self._dirs(vol)
        for p in dirs - self.known_dirs:         # new empty folders too
            os.makedirs(self._native(p), exist_ok=True)
        for p in sorted(self.known_dirs - dirs, key=len, reverse=True):
            try:                                 # deleted or renamed on the Mac
                os.rmdir(self._native(p))        # only if nothing of Linux is left in it
            except OSError:
                pass
        self.known = state
        self.known_dirs = dirs
        self.dirty = False
        return True

    def _native(self, p):
        return os.path.join(self.folder, *(c.replace("/", ":") for c in p))

    def _write(self, p, obj, make_rez_code, parse_file):
        native = self._native(p)
        os.makedirs(os.path.dirname(native), exist_ok=True)
        data = bytes(obj.data)
        if bytes(obj.type) in TEXT_TYPES:
            data = data.decode("mac_roman").replace("\r", "\n").encode("utf-8")
        with open(native, "wb") as f:
            f.write(data)
        info = bytes(obj.type) + bytes(obj.creator)
        from .mactypes import guess
        kind = guess(p[-1], data[:64])
        known = kind.type + kind.creator if kind else None
        if any(info) and info != b"????????" and info != known:
            with open(native + ".idump", "wb") as f:
                f.write(info)
        else:
            _remove(native + ".idump")
        if obj.rsrc:
            with open(native + ".rdump", "wb") as f:
                f.write(make_rez_code(parse_file(bytes(obj.rsrc)), ascii_clean=True))
        else:
            _remove(native + ".rdump")
        self.synced += 1

    def _delete(self, p):
        """A file the Mac deleted goes to the GNOME Trash, not away for good."""
        native = self._native(p)
        for path in (native, native + ".idump", native + ".rdump"):
            if os.path.lexists(path):
                _trash(path)
        self.synced += 1


def _guess_type(obj, p):
    """Type and creator for a Linux file without a .idump (mactypes.py)."""
    from .mactypes import guess
    kind = guess(p[-1], bytes(obj.data[:64]))
    if kind is None:
        return
    obj.type, obj.creator = kind.type, kind.creator
    if kind.type in TEXT_TYPES:
        try:
            text = bytes(obj.data).decode("utf-8")
        except UnicodeDecodeError:
            return
        obj.data = text.replace("\r\n", "\n").replace("\n", "\r").encode("mac_roman", "replace")


def _trash(path):
    try:
        from gi.repository import Gio
        Gio.File.new_for_path(path).trash(None)
        return
    except Exception:                         # noqa: BLE001 - no GIO, or no trash here
        pass
    _remove(path)


def _remove(path):
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
