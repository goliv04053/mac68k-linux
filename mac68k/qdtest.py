"""A tiny stand-in for the Toolbox, only for testing the window bridge
before a ROM is available.

With a ROM, QuickDraw, the Window Manager and the Event Manager come
from the ROM and the System, and this module is not used. Without one,
it answers the handful of traps the test program (tests/demo/demo.s)
calls, keeping the same memory layout a Mac uses (GrafPort,
WindowRecord, EventRecord, QuickDraw globals below A5), so that the
bridge in rootless.py is exercised exactly as it will be with the ROM:
windows are created at a slot, their port draws into the window's own
bitmap, and clicks and keys arrive through the event queue.

Regions here are rectangles only, and drawing is black and white with
solid patterns: enough for the test, not a QuickDraw.
"""

from . import machine as M
from . import rootless as R

# memory for this stand-in's own blocks (the test program has no heap of its own)
HEAP_LO = 0x00100000
HEAP_HI = 0x003E0000

# low memory
Ticks = 0x16A
WindowList = 0x9D6
CurrentA5 = 0x904

# FindWindow results
inDesk, inMenuBar, inSysWindow, inContent, inDrag, inGrow, inGoAway = 0, 1, 2, 3, 4, 5, 6

# GrafPort / WindowRecord offsets (Inside Macintosh I)
portBits, portRect, visRgn, clipRgn = 2, 16, 24, 28
bkPat, fillPat, pnLoc, pnSize, pnMode, pnPat, pnVis = 32, 40, 48, 52, 56, 58, 66
windowKind, wVisible, hilited, goAwayFlag = 108, 110, 111, 112
strucRgn, contRgn, updateRgn, titleHandle, nextWindow, refCon = 114, 118, 122, 134, 144, 152
WINDOW_SIZE = 156

BIG = (-32767, -32767, 32767, 32767)


class ExitToShell(Exception):
    pass


class Unimplemented(Exception):
    pass


def _sect(a, b):
    t, l, bt, r = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    return (t, l, bt, r) if t < bt and l < r else None


class TestToolbox:
    def __init__(self, m, bridge):
        self.m = m
        self.bridge = bridge
        self.heap = HEAP_LO
        self.internal = []          # activate events, which come before the others
        self.need_update = []       # windows with something to redraw, in creation order
        self.idle = False
        self.traps = {
            0xA86E: self.InitGraf, 0xA8FE: self.noop, 0xA912: self.InitWindows,
            0xA850: self.noop, 0xA9B4: self.noop,
            0xA913: self.NewWindow, 0xA914: self.DisposeWindow, 0xA91F: self.SelectWindow,
            0xA924: self.FrontWindow, 0xA92C: self.FindWindow, 0xA91E: self.TrackGoAway,
            0xA922: self.BeginUpdate, 0xA923: self.EndUpdate, 0xA91A: self.SetWTitle,
            0xA873: self.SetPort, 0xA874: self.GetPort,
            0xA871: self.GlobalToLocal, 0xA870: self.LocalToGlobal,
            0xA893: self.MoveTo, 0xA891: self.LineTo, 0xA89B: self.PenSize,
            0xA8A1: self.FrameRect, 0xA8A2: self.PaintRect, 0xA8A3: self.EraseRect,
            0xA8A4: self.InvertRect,
            0xA970: self.GetNextEvent, 0xA860: self.WaitNextEvent,
            0xA9F4: self.ExitToShell,
        }

    # -- plumbing ----------------------------------------------------------------------------
    def trap(self, op):
        fn = self.traps.get(op & 0xFBFF if op & 0x0800 else op)
        if fn is None:
            raise Unimplemented("trap %04X não emulado pelo Toolbox de teste" % op)
        fn()

    def noop(self):
        pass

    def alloc(self, n):
        a = self.heap
        self.heap = (a + n + 3) & ~3
        if self.heap > HEAP_HI:
            raise M.MachineError("memória do Toolbox de teste esgotada")
        self.m.wbytes(a, b"\0" * n)
        return a

    def new_rgn(self, r):
        h = self.alloc(4)
        p = self.alloc(10)
        self.m.w32(h, p)
        self.set_rgn(h, r)
        return h

    def set_rgn(self, h, r):
        p = self.m.r32(h)
        self.m.w16(p, 10)
        self.m.wrect(p + 2, r)

    def rgn_box(self, h):
        return self.m.rect(self.m.r32(h) + 2)

    def the_port(self):
        return self.m.r32(self.m.r32(self.m.a(5)))

    def result(self, v, size=2):
        """Stores a function result in the space the caller pushed."""
        (self.m.w32 if size == 4 else self.m.w16)(self.m.sp, v)

    def result_bool(self, v):
        self.m.w16(self.m.sp, 0x0100 if v else 0)

    # -- QuickDraw ---------------------------------------------------------------------------
    def InitGraf(self):
        m = self.m
        p = m.pop32()                         # @thePort
        m.w32(m.a(5), p)
        m.w32(p, 0)
        for off, v in {-8: 0, -16: 0xFFFFFFFF, -24: 0xAA55AA55, -32: 0x88228822, -40: 0x77DD77DD}.items():
            m.w32(p + off, v)
            m.w32(p + off + 4, v)
        m.w32(p - 122, 0x005F0000)            # screenBits: a 512 x 342 screen nobody shows
        m.w16(p - 118, 64)
        m.wrect(p - 116, (0, 0, 342, 512))
        m.w32(p - 126, 1)                     # randSeed

    def SetPort(self):
        self.m.w32(self.m.r32(self.m.a(5)), self.m.pop32())

    def GetPort(self):
        a = self.m.pop32()
        self.m.w32(a, self.the_port())

    def GlobalToLocal(self):
        a = self.m.pop32()
        top, left = self.m.rect(self.the_port() + portBits + 6)[:2]
        v, h = self.m.point(a)
        self.m.w16(a, v + top)
        self.m.w16(a + 2, h + left)

    def LocalToGlobal(self):
        a = self.m.pop32()
        top, left = self.m.rect(self.the_port() + portBits + 6)[:2]
        v, h = self.m.point(a)
        self.m.w16(a, v - top)
        self.m.w16(a + 2, h - left)

    def MoveTo(self):
        v, h = self.m.pops16(), self.m.pops16()
        p = self.the_port()
        self.m.w16(p + pnLoc, v)
        self.m.w16(p + pnLoc + 2, h)

    def PenSize(self):
        height, width = self.m.pops16(), self.m.pops16()
        p = self.the_port()
        self.m.w16(p + pnSize, height)
        self.m.w16(p + pnSize + 2, width)

    def LineTo(self):
        v1, h1 = self.m.pops16(), self.m.pops16()
        p = self.the_port()
        v0, h0 = self.m.point(p + pnLoc)
        ph, pw = self.m.point(p + pnSize)
        dv, dh = abs(v1 - v0), abs(h1 - h0)
        sv, sh = (1 if v1 > v0 else -1), (1 if h1 > h0 else -1)
        err, v, h = dh - dv, v0, h0
        while True:
            self.fill(p, (v, h, v + ph, h + pw), "black")
            if (v, h) == (v1, h1):
                break
            e2 = 2 * err
            if e2 > -dv:
                err -= dv
                h += sh
            if e2 < dh:
                err += dh
                v += sv
        self.m.w16(p + pnLoc, v1)
        self.m.w16(p + pnLoc + 2, h1)

    def FrameRect(self):
        r = self.m.rect(self.m.pop32())
        p = self.the_port()
        ph, pw = self.m.point(p + pnSize)
        t, l, b, rt = r
        if b - t < 1 or rt - l < 1:
            return
        for e in ((t, l, t + ph, rt), (b - ph, l, b, rt), (t, l, b, l + pw), (t, rt - pw, b, rt)):
            self.fill(p, e, "black")

    def PaintRect(self):
        self.fill(self.the_port(), self.m.rect(self.m.pop32()), "black")

    def EraseRect(self):
        self.fill(self.the_port(), self.m.rect(self.m.pop32()), "white")

    def InvertRect(self):
        self.fill(self.the_port(), self.m.rect(self.m.pop32()), "invert")

    def fill(self, port, r, mode):
        """Sets, clears or inverts the pixels of rect r (local coordinates) in a
        port, through its portBits, clipped like QuickDraw clips."""
        m = self.m
        base = m.r32(port + portBits)
        rb = m.r16(port + portBits + 4) & 0x3FFF
        bounds = m.rect(port + portBits + 6)
        clip = BIG
        for c in (m.rect(port + portRect), bounds, self.rgn_box(m.r32(port + visRgn)),
                  self.rgn_box(m.r32(port + clipRgn))):
            clip = _sect(clip, c) if clip else None
        r = _sect(r, clip) if clip else None
        if not r:
            return
        t, l, b, rt = r
        x0, x1 = l - bounds[1], rt - bounds[1]          # pixel columns [x0, x1)
        b0, b1 = x0 >> 3, (x1 - 1) >> 3
        for y in range(t - bounds[0], b - bounds[0]):
            a = (base + y * rb + b0) & 0xFFFFFF
            row = bytearray(m.rbytes(a, b1 - b0 + 1))
            for i in range(len(row)):
                lo = max(x0 - (b0 + i) * 8, 0)
                hi = min(x1 - (b0 + i) * 8, 8)
                mask = (0xFF >> lo) & (0xFF << (8 - hi)) & 0xFF
                if mode == "black":
                    row[i] |= mask
                elif mode == "white":
                    row[i] &= ~mask & 0xFF
                else:
                    row[i] ^= mask
            m.wbytes(a, bytes(row))

    # -- Window Manager -----------------------------------------------------------------------
    def InitWindows(self):
        self.m.w32(WindowList, 0)

    def window_list(self):
        out, w = [], self.m.r32(WindowList)
        while w:
            out.append(w)
            w = self.m.r32(w + nextWindow)
        return out

    def set_window_list(self, ws):
        self.m.w32(WindowList, ws[0] if ws else 0)
        for a, b in zip(ws, ws[1:] + [0]):
            self.m.w32(a + nextWindow, b)

    def NewWindow(self):
        m = self.m
        ref = m.pop32()
        goaway = m.pop_bool()
        behind = m.pop32()
        proc = m.pops16()
        visible = m.pop_bool()
        title = m.pstr(m.pop32())
        requested = m.rect(m.pop32())
        w = m.pop32() or self.alloc(WINDOW_SIZE)
        slot, rect = self.bridge.place(requested)
        top, left, bottom, right = rect
        hgt, wid = bottom - top, right - left
        m.wbytes(w, b"\0" * WINDOW_SIZE)
        m.wrect(w + portRect, (0, 0, hgt, wid))
        m.w32(w + visRgn, self.new_rgn((0, 0, hgt, wid)))
        m.w32(w + clipRgn, self.new_rgn(BIG))
        for off, v in ((bkPat, 0), (fillPat, 0xFFFFFFFF), (pnPat, 0xFFFFFFFF)):
            m.w32(w + off, v)
            m.w32(w + off + 4, v)
        m.w16(w + pnSize, 1)
        m.w16(w + pnSize + 2, 1)
        m.w16(w + pnMode, 8)                          # patCopy
        m.w16(w + windowKind, 8)                      # userKind
        m.w8(w + wVisible, 0xFF if visible else 0)
        m.w8(w + goAwayFlag, 0xFF if goaway else 0)
        m.w32(w + strucRgn, self.new_rgn((top - R.TITLE_H, left - 1, bottom + 1, right + 1)))
        m.w32(w + contRgn, self.new_rgn(rect))
        m.w32(w + updateRgn, self.new_rgn(rect))
        th = self.alloc(4)
        tp = self.alloc(len(title) + 1)
        m.w8(tp, len(title))
        m.wbytes(tp + 1, title)
        m.w32(th, tp)
        m.w32(w + titleHandle, th)
        m.w32(w + refCon, ref)
        win = self.bridge.adopt(w, slot, rect, requested, title.decode("mac_roman"), proc, goaway, visible)
        base, rb, bounds = win.port_bits()
        m.w32(w + portBits, base)
        m.w16(w + portBits + 4, rb)
        m.wrect(w + portBits + 6, bounds)
        ws = self.window_list()
        old_front = ws[0] if ws else 0
        if behind == 0xFFFFFFFF or not ws:
            ws.insert(0, w)
        else:
            ws.insert(ws.index(behind) + 1 if behind in ws else len(ws), w)
        self.set_window_list(ws)
        if visible:
            self.need_update.append(w)
            if ws[0] == w:
                self.activate(w, old_front)
        m.w32(m.sp, w)

    def activate(self, new, old):
        if old:
            self.m.w8(old + hilited, 0)
            self.internal.append((R.activateEvt, old, 0))
        self.m.w8(new + hilited, 0xFF)
        self.internal.append((R.activateEvt, new, R.activeFlag))

    def SelectWindow(self):
        w = self.m.pop32()
        ws = self.window_list()
        if not ws or ws[0] == w:
            return
        old = ws[0]
        ws.remove(w)
        ws.insert(0, w)
        self.set_window_list(ws)
        self.activate(w, old)
        self.bridge.selected(w)

    def FrontWindow(self):
        ws = [w for w in self.window_list() if self.m.r8(w + wVisible)]
        self.result(ws[0] if ws else 0, 4)

    def DisposeWindow(self):
        w = self.m.pop32()
        ws = self.window_list()
        was_front = ws and ws[0] == w
        if w in ws:
            ws.remove(w)
        self.set_window_list(ws)
        if w in self.need_update:
            self.need_update.remove(w)
        self.internal = [e for e in self.internal if e[1] != w]
        self.bridge.disposed(w)
        if was_front and ws:
            self.activate(ws[0], 0)
            self.bridge.selected(ws[0])

    def SetWTitle(self):
        title = self.m.pstr(self.m.pop32())
        w = self.m.pop32()
        self.bridge.retitled(w, title.decode("mac_roman"))

    def FindWindow(self):
        m = self.m
        out = m.pop32()
        v, h = m.s16(m.sp), m.s16(m.sp + 2)
        m.sp = m.sp + 4
        part, found = inDesk, 0
        for w in self.window_list():
            if not m.r8(w + wVisible):
                continue
            t, l, b, r = self.rgn_box(m.r32(w + contRgn))
            if t <= v < b and l <= h < r:
                part, found = inContent, w
                break
            if t - R.TITLE_H <= v < t and l - 1 <= h < r + 1:
                found = w
                close = m.r8(w + goAwayFlag) and t - 15 <= v < t - 4 and l + 8 <= h < l + 19
                part = inGoAway if close else inDrag
                break
        m.w32(out, found)
        self.result(part)

    def TrackGoAway(self):
        self.m.sp = self.m.sp + 8                  # pt, w
        self.result_bool(True)                     # the button is already up

    def BeginUpdate(self):
        self.m.pop32()

    def EndUpdate(self):
        w = self.m.pop32()
        if w in self.need_update:
            self.need_update.remove(w)

    # -- Event Manager ------------------------------------------------------------------------
    def _event(self, mask, rec):
        m = self.m
        ev = None
        for i, (what, w, mods) in enumerate(self.internal):
            if mask & (1 << what):
                del self.internal[i]
                ev = (what, w, self.bridge.mouse, mods)
                break
        if ev is None:
            ev = self.bridge.next_event(mask)
        if ev is None and mask & (1 << R.updateEvt) and self.need_update:
            ev = (R.updateEvt, self.need_update[0], self.bridge.mouse, 0)
        got = ev is not None
        if not got:
            self.idle = True
            ev = (R.nullEvent, 0, self.bridge.mouse, 0 if self.bridge.button else R.btnState)
        what, msg, where, mods = ev
        m.w16(rec, what)
        m.w32(rec + 2, msg)
        m.w32(rec + 6, m.r32(Ticks))
        m.w16(rec + 10, where[0])
        m.w16(rec + 12, where[1])
        m.w16(rec + 14, mods)
        return got

    def GetNextEvent(self):
        rec = self.m.pop32()
        mask = self.m.pop16()
        self.result_bool(self._event(mask, rec))

    def WaitNextEvent(self):
        m = self.m
        m.pop32()                                  # mouseRgn
        m.pop32()                                  # sleep
        rec = m.pop32()
        mask = m.pop16()
        self.result_bool(self._event(mask, rec))

    def ExitToShell(self):
        self.bridge.exit()
        raise ExitToShell()
