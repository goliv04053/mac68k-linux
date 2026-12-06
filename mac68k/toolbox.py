"""Calling the Mac's Toolbox from Python, and what the GNOME side needs
from it: the windows and the menus of the running program.

(Hiding the Mac's menu bar by setting MBarHeight to 0, as HyperCard's own
"hide menubar" does, was tried: HyperCard 1.2.5 then loops forever, so the
GNOME side crops the bar off the screen instead.)

Toolbox routines use the Pascal convention: the caller makes room for the
result, pushes the arguments and calls the trap; the routine pops the
arguments and finds them right above its return address. So call() can't
use Classic.execute68k_trap, which puts the trap on the stack: it pushes
the arguments and runs the trap from a two-word stub (the trap, then
EXEC_RETURN) outside the stack. It must run in the program's context (from
an EMUL_OP the program reaches, never from an interrupt).
"""

import struct

# low memory (Inside Macintosh)
MBarHeight, MenuList, GrayRgn, WindowList = 0xBAA, 0xA1C, 0x9EE, 0x9D6
CHECK_MARK, APPLE_MARK = 0x12, 0x14

# WindowRecord offsets
windowKind, wVisible, strucRgn, nextWindow = 108, 110, 114, 144


def call(mac, trap, *args, result=0):
    """Calls Toolbox `trap` with Pascal arguments: each is (size, value),
    size 2 or 4. Returns the function result (`result` bytes, 0 for a
    procedure), unsigned."""
    from .classic import CALL_STUB, EXEC_RETURN, ROM_BASE
    m = mac.m
    stub = ROM_BASE + CALL_STUB
    m.mv[stub:stub + 4] = struct.pack(">HH", trap, EXEC_RETURN)
    sp0, pc0 = m.sp, m.pc
    sp = sp0 - result
    for size, value in args:
        sp -= size
        if size == 2:
            m.w16(sp, value & 0xFFFF)
        else:
            m.w32(sp, value & 0xFFFFFFFF)
    m.sp = sp
    m.pc = stub
    try:
        mac.run_nested()                    # with the program's A5 and the rest
        if result == 2:
            return m.r16(m.sp)
        if result == 4:
            return m.r32(m.sp)
        return None
    finally:
        m.sp, m.pc = sp0, pc0


def rect_bytes(top, left, bottom, right):
    return struct.pack(">4h", top, left, bottom, right)


def windows(m):
    """The visible windows, front to back: (address, kind, (t, l, b, r) of
    the structure region in global coordinates)."""
    out = []
    w = m.r32(WindowList)
    seen = 0
    while w and seen < 64:
        if m.r8(w + wVisible):
            rgn = m.r32(m.r32(w + strucRgn))
            box = tuple(m.s16(rgn + 2 + 2 * i) for i in range(4))
            out.append((w, m.s16(w + windowKind), box))
        w = m.r32(w + nextWindow)
        seen += 1
    return out


def _menu_entries(m):
    """(menu handle, left edge) of each menu in the menu bar."""
    h = m.r32(MenuList)
    ml = m.r32(h) if h else 0
    if not ml:
        return []
    last = m.r16(ml)
    if last > 6 * 64:
        return []
    return [(m.r32(ml + off), m.s16(ml + off + 4)) for off in range(6, last + 6, 6)]


def menu_left(m, menu_id):
    """Where the title of menu `menu_id` starts in the menu bar, or None."""
    for mh, left in _menu_entries(m):
        mi = m.r32(mh) if mh else 0
        if mi and m.s16(mi) == menu_id:
            return left
    return None


def menus(m):
    """The menu bar of the running program: a list of
    (menu id, title, enabled, [(text, enabled, key, mark) or None for a
    divider]). Titles and items are Mac Roman strings."""
    out = []
    for mh, _ in _menu_entries(m):
        mi = m.r32(mh) if mh else 0
        if not mi:
            continue
        menu_id = m.s16(mi)
        flags = m.r32(mi + 10)
        n = m.r8(mi + 14)
        title = bytes(m.rbytes(mi + 15, n))
        p = mi + 15 + n
        items = []
        index = 1
        while m.r8(p) and len(items) < 128:
            n = m.r8(p)
            text = bytes(m.rbytes(p + 1, n))
            key, mark = m.r8(p + 2 + n), m.r8(p + 3 + n)
            if text.startswith(b"-"):
                items.append(None)
            else:
                on = index > 31 or bool(flags >> index & 1)
                items.append((text.lstrip(b"\0").decode("mac_roman", "replace"),
                              on and bool(flags & 1), chr(key) if 32 < key < 127 else "",
                              mark == CHECK_MARK))
            p += 5 + n
            index += 1
        if title == bytes([APPLE_MARK]):
            title_s = ""
        else:
            title_s = title.decode("mac_roman", "replace")
        out.append((menu_id, title_s, bool(flags & 1), items))
    return out


def fourcc(s):
    return struct.unpack(">I", s.encode("mac_roman"))[0]


CurApRefNum = 0x900


def bundle_icons(mac):
    """The running program's icons as the Finder shows them, by file type:
    {b"APPL": its own icon, b"STAK": its documents', ...}, each 128 bytes of
    32x32 picture and 128 of mask (an ICN#), found through its BNDL and FREF
    resources. A program without a BNDL gets its first ICN# as APPL. Runs in
    the program's context."""
    m = mac.m
    ref = m.s16(CurApRefNum)
    old = call(mac, 0xA994, result=2)                          # CurResFile
    call(mac, 0xA998, (2, ref))                                # UseResFile
    try:
        locals_ = {}                                           # local id -> type
        bndl = _get1(mac, "BNDL", None)
        icon_ids = {}
        if bndl:
            for i in range(1, call(mac, 0xA80D, (4, fourcc("FREF")), result=2) + 1):
                h = call(mac, 0xA80E, (4, fourcc("FREF")), (2, i), result=4)   # Get1IndResource
                p = m.r32(h) if h else 0
                if p:
                    locals_.setdefault(m.s16(p + 4), bytes(m.rbytes(p, 4)))
            p = m.r32(bndl)
            ntypes = m.s16(p + 6) + 1
            q = p + 8
            for _ in range(ntypes if 0 < ntypes < 16 else 0):
                rtype, n = m.r32(q), m.s16(q + 4) + 1
                q += 6
                for _ in range(n if 0 < n < 64 else 0):
                    if rtype == fourcc("ICN#") and m.s16(q) in locals_:
                        icon_ids[locals_[m.s16(q)]] = m.s16(q + 2)
                    q += 4
        icons = {}
        for ftype, rid in icon_ids.items():
            h = _get1(mac, "ICN#", rid)
            p = m.r32(h) if h else 0
            if p:
                icons[ftype] = bytes(m.rbytes(p, 256))
        if b"APPL" not in icons and call(mac, 0xA80D, (4, fourcc("ICN#")), result=2):
            h = call(mac, 0xA80E, (4, fourcc("ICN#")), (2, 1), result=4)
            p = m.r32(h) if h else 0
            if p:
                icons[b"APPL"] = bytes(m.rbytes(p, 256))
        return icons
    finally:
        call(mac, 0xA998, (2, old))


def app_icon(mac):
    """The running program's own icon (an ICN#), or None."""
    return bundle_icons(mac).get(b"APPL")


def _get1(mac, rtype, rid):
    """Get1Resource, or with rid None the first resource of the type."""
    if rid is None:
        if not call(mac, 0xA80D, (4, fourcc(rtype)), result=2):   # Count1Resources
            return 0
        return call(mac, 0xA80E, (4, fourcc(rtype)), (2, 1), result=4)
    return call(mac, 0xA81F, (4, fourcc(rtype)), (2, rid), result=4)


def icon_png(icon, path, scale=4):
    """Writes a 32x32 ICN# (picture + mask) as a PNG with transparency."""
    import zlib
    size = 32 * scale
    rows = []
    for y in range(size):
        row = bytearray(b"\0")
        sy = y // scale
        for x in range(size):
            sx = x // scale
            bit = 0x80 >> (sx & 7)
            black = icon[sy * 4 + sx // 8] & bit
            opaque = icon[128 + sy * 4 + sx // 8] & bit
            row += bytes((0, 0, 0, 255)) if black else bytes((255, 255, 255, 255 if opaque else 0))
        rows.append(bytes(row))

    def chunk(kind, body):
        return (struct.pack(">I", len(body)) + kind + body
                + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(b"".join(rows), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
