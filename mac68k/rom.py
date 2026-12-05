"""Reading the ROM file the user supplies.

mac68k never ships a ROM: the user points it at a dump of the ROM of a Mac
they own. This module checks that the file is a whole, intact 68k Mac ROM
and says which Mac it comes from.

Two things identify a ROM:

* the checksum Apple keeps in its first four bytes: the sum of every
  big-endian 16-bit word after them, modulo 2**32. If it doesn't match,
  the file is truncated or damaged;
* the ROM version word at offset 8, which tells the family (the same test
  Basilisk II's CheckROM() makes).

Known checksums only give the exact model's name; an unknown ROM of a
known family still loads.
"""

import os
import struct

# version word at offset 8 -> family
FAMILIES = {
    0x0000: ("64k", "Macintosh 128K/512K (ROM de 64 KB)"),
    0x0075: ("plus", "Macintosh Plus/512Ke (ROM de 128 KB)"),
    0x0276: ("classic", "Macintosh SE/Classic (ROM de 256 ou 512 KB)"),
    0x0178: ("ii", "Macintosh II, não 32 bits (ROM de 256 KB)"),
    0x067C: ("ii32", "Macintosh II 32 bits, LC ou Quadra (ROM de 512 KB ou 1 MB)"),
}

# checksum -> model (the ones we are sure of; others show the family only)
MODELS = {
    0x4D1EEEE1: "Macintosh Plus, versão 1",
    0x4D1EEAE1: "Macintosh Plus, versão 2",
    0x4D1F8172: "Macintosh Plus, versão 3",
    0xB2E362A8: "Macintosh SE",
    0xA49F9914: "Macintosh Classic",
    0x368CADFE: "Macintosh IIci",
}

# what this version of mac68k can boot: the ROM patches are at fixed
# addresses of one ROM, so support goes by checksum, not by family
BOOTABLE = {0xA49F9914}                 # Macintosh Classic

SIZES = (64 << 10, 128 << 10, 256 << 10, 512 << 10, 1 << 20)


class RomError(Exception):
    pass


def checksum(data, end=None):
    """Apple's ROM checksum: the 16-bit words after the first four bytes, summed."""
    body = data[4:end]
    if len(body) % 2:
        body += b"\0"
    words = struct.unpack(">%dH" % (len(body) // 2), body)
    return sum(words) & 0xFFFFFFFF


class Rom:
    def __init__(self, data, path=None):
        if len(data) not in SIZES:
            raise RomError("tamanho %d bytes não é de uma ROM 68k (64 KB a 1 MB)" % len(data))
        self.data = bytes(data)
        self.path = path
        self.stored = struct.unpack(">I", data[:4])[0]
        self.version = struct.unpack(">H", data[8:10])[0]
        # The Mac Classic's ROM is the SE's 256 KB plus a 256 KB ROM disk
        # (System 6.0.3) that the checksum doesn't cover.
        end = 256 << 10 if self.version == 0x0276 and len(data) == 512 << 10 else None
        self.computed = checksum(data, end)
        self.family, self.family_name = FAMILIES.get(self.version, (None, None))

    @classmethod
    def load(cls, path):
        with open(path, "rb") as f:
            data = f.read((1 << 20) + 1)
        return cls(data, path)

    @property
    def intact(self):
        return self.stored == self.computed

    @property
    def model(self):
        return MODELS.get(self.stored)

    @property
    def supported(self):
        return self.intact and self.stored in BOOTABLE

    def describe(self):
        lines = []
        name = self.model or self.family_name or "ROM desconhecida (versão %04X)" % self.version
        lines.append(name)
        lines.append("tamanho: %d KB" % (len(self.data) >> 10))
        lines.append("soma de verificação: %08X (%s)" % (
            self.stored, "confere" if self.intact else "NÃO confere, calculada %08X" % self.computed))
        if not self.intact:
            lines.append("o arquivo está incompleto ou danificado")
        elif self.supported:
            lines.append("suportada por esta versão do mac68k")
        else:
            lines.append("ainda não suportada (por enquanto só a ROM do Mac Classic)")
        return "\n".join(lines)


def find_roms(folder):
    """The intact ROMs in a folder (not recursive), best first."""
    found = []
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return found
    for name in names:
        p = os.path.join(folder, name)
        try:
            if os.path.getsize(p) not in SIZES:
                continue
            r = Rom.load(p)
        except (OSError, RomError):
            continue
        if r.intact and r.family:
            found.append(r)
    found.sort(key=lambda r: (not r.supported, r.path))
    return found
