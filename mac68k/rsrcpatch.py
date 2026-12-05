"""Patches to System resources as they are loaded (through vCheckLoad).

Some System files replace ROM code with their own versions that talk to
the hardware (the Time Manager through the VIA timer, ADBOp, LocalTalk
through the SCC). Since the ROM patches already answer those in Python,
the System's replacements are switched off here as each resource comes
into memory.

Port of Basilisk II's rsrc_patches.cpp (GPL-2.0 or later, (C) 1997-2008
Christian Bauer and the Basilisk II developers). Left out: the 'boot'
fake-handle patch (our ROM is already write-protected) and the audio
component (no sound yet).
"""

import struct

NOP, RTS, JMP_A0, JMP_ABS = 0x4E71, 0x4E75, 0x4ED0, 0x4EF9
EMUL_FIX_BOOTSTACK, EMUL_SCSI_DISPATCH, EMUL_BLOCK_MOVE = 0x7108, 0x7128, 0x7130
ROM85_VALUE = 0x028E


def fourcc(s):
    return struct.unpack(">I", s.encode("latin-1"))[0]


def _find(data, pattern, start=0):
    """Basilisk II's find_rsrc_data: offset of `pattern`, or 0 (also when
    the pattern is at offset 0, as there)."""
    i = data.find(pattern, start)
    return i if i > 0 else 0


def check_load(m, rtype, rid, addr, size):
    """Patches the resource just loaded at `addr` (`size` bytes). Returns
    a short description of what was patched, or None."""
    data = m.rbytes(addr, size)

    def put(ofs, *words):
        for i, w in enumerate(words):
            if w is not None:
                m.w16(addr + ofs + 2 * i, w)

    done = []
    key = (rtype, rid)
    if key == (fourcc("boot"), 3):
        b = _find(data, bytes((0x22, 0x00, 0xE4, 0x89, 0x90, 0x81, 0x22, 0x40)))
        if b:
            put(b + 6, EMUL_FIX_BOOTSTACK)
            done.append("pilha de boot")
    elif key == (fourcc("PTCH"), 630):
        b = _find(data, bytes((0x30, 0x3C, 0x00, 0x58, 0xA2, 0x47)))
        if b:                                       # Time Manager, 6.0.3
            put(b + 4, NOP)
            put(b + 14, NOP)
            put(b + 24, NOP)
            done.append("Time Manager (6.0.3)")
        b = _find(data, bytes((0x70, 0x58, 0xA2, 0x47)))
        if b:                                       # Time Manager, 6.0.8
            put(b + 2, NOP)
            put(b + 10, NOP)
            put(b + 18, NOP)
            done.append("Time Manager (6.0.8)")
        b = _find(data, bytes((0x22, 0x78, 0x01, 0xD4, 0x70, 0x7F, 0xC0, 0x29, 0x1A, 0x00,
                               0xC0, 0x29, 0x1C, 0x00)))
        if b:                                       # level 1 dispatcher, 7.5.3
            # it picks the handler from the VIA's flags, which mac68k has
            # not got: always the 60 Hz one, which asks mac68k (ADB too)
            put(b + 4, 0x7002, NOP, NOP, NOP, NOP)
            done.append("interrupção da VIA (System 7)")
    elif key == (fourcc("ptch"), 26):
        b = _find(data, bytes((0x40, 0x83, 0x36, 0x10)))
        if b:
            a = 0x400000 + 0x33610
            put(b, a >> 16, a & 0xFFFF)
            done.append("trap ABC4")
    elif key in ((fourcc("ptch"), 34), (fourcc("lpch"), 6)):
        # 6.0.8's ptch 34, and System 7's ADB Manager for the SE and the
        # Classic (lpch 6, 7.5.3): same code, same patches
        b = _find(data, bytes((0x22, 0x78, 0x01, 0xD4, 0x10, 0x11, 0x02, 0x00, 0x00, 0x30)))
        if b:
            put(b + 14, NOP)
            done.append("espera pela VIA")
        b = _find(data, bytes((0x21, 0xC0, 0x05, 0xF0)))
        if b:
            put(b, NOP, NOP)
            done.append("ADBOp")
        # System 7 installs its ADBOp as a linked patch: send it to the ROM's,
        # which mac68k answers (the ROM patch at 0x3880)
        b = _find(data, bytes((0x48, 0xE7, 0x10, 0x30, 0x26, 0x78, 0x0C, 0xF8, 0x40, 0xE7,
                               0x00, 0x7C, 0x07, 0x00, 0x22, 0x6B, 0x01, 0x48)))
        if b:
            a = 0x400000 + 0x3880
            put(b, JMP_ABS, a >> 16, a & 0xFFFF)
            done.append("ADBOp (System 7)")
    elif key == (fourcc("gpch"), 750):
        b = _find(data, bytes((0x20, 0x5F, 0x22, 0x5F, 0x0C, 0x38, 0x00, 0x04, 0x01, 0x2F)))
        if b:
            put(b + 4, EMUL_BLOCK_MOVE, 0x7000, RTS)
            done.append("BlockMove")
    elif key == (fourcc("lpch"), 24):
        b = _find(data, bytes((0x70, 0x59, 0xA2, 0x47)))
        if b:
            put(b + 2, NOP)
            put(b + 10, NOP)
            put(b + 26, NOP)
            done.append("Time Manager (7.x)")
    elif key == (fourcc("lpch"), 31):
        b = _find(data, bytes((0x20, 0x78, 0x01, 0xD4, 0x08, 0xD0, 0x00, 0x07, 0x4E, 0x75)))
        if b:
            put(b, RTS)
            done.append("vSoundDead")
        b = _find(data, bytes((0x0C, 0x6F, 0x00, 0x0E, 0x00, 0x04, 0x66, 0x0C)))
        if b:
            put(b, EMUL_SCSI_DISPATCH, 0x2E49, JMP_A0)
            done.append("SCSI Manager")
    elif key == (fourcc("inst"), -19069):
        b = _find(data, bytes((0x30, 0x3C, 0xA1, 0x93, 0xA2, 0x47)))
        if b:
            put(b + 4, NOP)
            done.append("Microseconds (QuickTime)")
    elif key == (fourcc("DRVR"), -20066):
        b = _find(data, bytes((0x28, 0x78, 0x01, 0xD8, 0x48, 0xC7, 0x20, 0x0C, 0xD0, 0x87, 0x20, 0x40, 0x1C, 0x10)))
        if b:
            put(b + 12, 0x7A00)
            done.append(".Infra")
    elif key == (fourcc("ltlk"), 0):
        put(0, JMP_A0, 0x7000, RTS)
        done.append("LocalTalk desligado")
    elif key == (fourcc("DRVR"), 41):
        b = _find(data, bytes((0x3A, 0x2E, 0x00, 0x0A, 0x55, 0x4F, 0x3E, 0xB8, 0x02, 0x8E,
                               0x30, 0x1F, 0x48, 0xC0, 0x24, 0x40, 0x20, 0x40)))
        if b:
            put(b + 4, 0x303C, ROM85_VALUE, NOP, NOP)
            done.append("ROM85")
    return ", ".join(done) or None
