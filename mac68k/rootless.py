"""Each Mac window in a window of its own on the Linux desktop.

The trick that lets the Mac's own Window Manager and QuickDraw run
unchanged: every Mac window lives in a "slot" of the Mac's global
coordinate space (which spans -32768..32767, of which a Mac Classic's
screen uses 512 x 342), far from every other window. No window ever
covers another one, so the Window Manager computes whole visible
regions, sends the right update events, and FindWindow finds the right
window with nothing patched.

Each window also draws into a bitmap of its own, outside the
application's memory (machine.WINDOW_LO..WINDOW_HI), instead of the
screen. QuickDraw addresses a pixel of a port as

    portBits.baseAddr + (v - bounds.top) * rowBytes + (h - bounds.left) / 8

and global = local - bounds.topLeft. So bounds keeps its usual meaning
(its top left corner is the global origin in local coordinates) and
baseAddr is moved back so that local (0, 0) lands on the first byte of
the window's own bitmap. Addresses wrap at 24 bits, like on the real
machine. QuickDraw clips to the portRect, so it never touches anything
outside that bitmap.

This module is toolkit-free: it keeps the windows and the event queue,
and tells a `ui` object (gtkui.py, or a test double) what to show.
"""

from . import machine as M

SLOT_W = 1280           # each slot: room for a window up to about 1200 x 940
SLOT_H = 1024
SLOT_X0 = 1024          # first slot, away from the real screen
SLOT_Y0 = 1024
SLOT_COLS = 24          # 24 x 30 slots fit the coordinate space

TITLE_H = 19            # standard document window: title bar above the content

# event codes (Inside Macintosh I, Event Manager)
nullEvent, mouseDown, mouseUp, keyDown, keyUp, autoKey, updateEvt, activateEvt = 0, 1, 2, 3, 4, 5, 6, 8
cmdKey, shiftKey, alphaLock, optionKey, controlKey = 0x0100, 0x0200, 0x0400, 0x0800, 0x1000
activeFlag = 0x0001
btnState = 0x0080       # set in `modifiers` while the button is up


class MacWindow:
    def __init__(self, wptr, slot, gy, gx, h, w):
        self.wptr = wptr
        self.slot = slot
        self.gy, self.gx = gy, gx          # global top left of the content
        self.h, self.w = h, w
        self.rowbytes = ((w + 15) // 16) * 2
        self.bitmap = 0
        self.title = ""
        self.proc_id = 0
        self.goaway = False
        self.visible = True
        self.wanted = None                 # where the application asked for it (global rect)
        self.ui = None                     # the toolkit's object for it

    @property
    def content_rect(self):
        """Global (top, left, bottom, right) of the content."""
        return (self.gy, self.gx, self.gy + self.h, self.gx + self.w)

    def global_point(self, v, h):
        return (self.gy + v, self.gx + h)

    def goaway_point(self):
        """A global point inside the close box of a standard window frame."""
        return (self.gy - TITLE_H // 2, self.gx + 13)

    def drag_point(self):
        """A global point in the title bar, away from the boxes."""
        return (self.gy - TITLE_H // 2, self.gx + self.w // 2)

    def port_bits(self):
        """(baseAddr, rowBytes, bounds) for the window's GrafPort."""
        base = (self.bitmap - self.gy * self.rowbytes - self.gx // 8) & 0xFFFFFF
        return base, self.rowbytes, (-self.gy, -self.gx, self.h, self.w)

    def pixels(self, m):
        """The content as 8-bit gray (0 black, 255 white), w bytes a row."""
        raw = m.rbytes(self.bitmap, self.rowbytes * self.h)
        rb, w = self.rowbytes, self.w
        out = bytearray()
        for y in range(self.h):
            out += b"".join(_GRAY[b] for b in raw[y * rb:(y + 1) * rb])[:w]
        return bytes(out)


_GRAY = [bytes(0 if (b >> (7 - i)) & 1 else 255 for i in range(8)) for b in range(256)]


class Bridge:
    def __init__(self, m, ui=None):
        self.m = m
        self.ui = ui
        self.windows = {}          # wptr -> MacWindow
        self.order = []            # front to back, like the Mac's window list
        self.events = []           # (what, message, (v, h), modifiers)
        self.free_slots = []
        self.next_slot = 0
        self.free_bitmaps = []     # (address, size)
        self.next_bitmap = M.WINDOW_LO
        self.mouse = (0, 0)
        self.button = False
        self.exited = False

    # -- slots and bitmaps -----------------------------------------------------------------
    def _take_slot(self):
        if self.free_slots:
            return self.free_slots.pop(0)
        n = self.next_slot
        self.next_slot += 1
        return n

    def slot_origin(self, slot):
        """Global (v, h) of the content's top left in a slot (multiples of 16)."""
        return (SLOT_Y0 + (slot // SLOT_COLS) * SLOT_H + 32,
                SLOT_X0 + (slot % SLOT_COLS) * SLOT_W + 16)

    def _alloc_bitmap(self, size):
        size = (size + 0xFFF) & ~0xFFF
        for i, (a, n) in enumerate(self.free_bitmaps):
            if n >= size:
                del self.free_bitmaps[i]
                if n > size:
                    self.free_bitmaps.append((a + size, n - size))
                return a, size
        a = self.next_bitmap
        if a + size > M.WINDOW_HI:
            raise M.MachineError("sem espaço para o bitmap de mais uma janela")
        self.next_bitmap += size
        return a, size

    def place(self, requested):
        """Where a new window goes: called before the Mac creates it, with
        the global rect the application asked for. Returns the slot and
        the global rect to create it at instead (same size)."""
        top, left, bottom, right = requested
        h, w = bottom - top, right - left
        if not (0 < w <= SLOT_W - 64 and 0 < h <= SLOT_H - 64):
            raise M.MachineError("janela de %d x %d pontos não cabe num lote" % (w, h))
        slot = self._take_slot()
        gy, gx = self.slot_origin(slot)
        return slot, (gy, gx, gy + h, gx + w)

    def adopt(self, wptr, slot, rect, requested, title="", proc_id=0, goaway=False, visible=True):
        """After the Mac created the window at `rect`: gives it its own
        bitmap (returned as port_bits() for the caller to store in the
        port) and shows it on the Linux side."""
        gy, gx, bottom, right = rect
        win = MacWindow(wptr, slot, gy, gx, bottom - gy, right - gx)
        win.bitmap, win.bitmap_size = self._alloc_bitmap(win.rowbytes * win.h)
        self.m.wbytes(win.bitmap, b"\0" * (win.rowbytes * win.h))
        win.title, win.proc_id, win.goaway, win.visible = title, proc_id, goaway, visible
        win.wanted = requested
        self.windows[wptr] = win
        self.order.insert(0, win)
        if self.ui:
            self.ui.create(win)
        return win

    # -- what the Mac did ------------------------------------------------------------------
    def selected(self, wptr):
        win = self.windows.get(wptr)
        if win is None:
            return
        self.order.remove(win)
        self.order.insert(0, win)
        if self.ui:
            self.ui.present(win)

    def disposed(self, wptr):
        win = self.windows.pop(wptr, None)
        if win is None:
            return
        self.order.remove(win)
        self.free_slots.append(win.slot)
        self.free_slots.sort()
        self.free_bitmaps.append((win.bitmap, win.bitmap_size))
        if self.ui:
            self.ui.destroy(win)

    def retitled(self, wptr, title):
        win = self.windows.get(wptr)
        if win:
            win.title = title
            if self.ui:
                self.ui.set_title(win)

    def exit(self):
        self.exited = True
        if self.ui:
            self.ui.quit()

    def flush(self):
        """Tells the ui which windows' bitmaps changed since the last call."""
        pages = set(self.m.take_dirty(M.WINDOW_LO, M.WINDOW_HI))
        if not pages:
            return []
        changed = []
        for win in self.windows.values():
            lo = win.bitmap & ~0xFFF
            hi = win.bitmap + win.rowbytes * win.h
            if any(p in pages for p in range(lo, hi, 0x1000)):
                changed.append(win)
                if self.ui:
                    self.ui.refresh(win)
        return changed

    # -- what the user did -----------------------------------------------------------------
    def post(self, what, message=0, where=None, modifiers=0):
        if where is None:
            where = self.mouse
        if not self.button:
            modifiers |= btnState
        self.events.append((what, message & 0xFFFFFFFF, where, modifiers))

    def mouse_down(self, win, v, h, modifiers=0):
        """A click at local (v, h) of a window's content."""
        self.mouse = win.global_point(v, h)
        self.button = True
        self.post(mouseDown, 0, self.mouse, modifiers)

    def mouse_up(self, win, v, h, modifiers=0):
        self.mouse = win.global_point(v, h)
        self.button = False
        self.post(mouseUp, 0, self.mouse, modifiers)

    def mouse_moved(self, win, v, h):
        self.mouse = win.global_point(v, h)

    def click_global(self, where):
        self.mouse = where
        self.button = True
        self.post(mouseDown, 0, where)
        self.button = False
        self.post(mouseUp, 0, where)

    def close_clicked(self, win):
        """The close button of the Linux window: a click in the Mac's close box,
        so the application decides (it may ask to save first)."""
        self.click_global(win.goaway_point())

    def focused(self, win):
        """The Linux window became active: if the Mac doesn't have it in front,
        a click in its title bar lets the application bring it there, as it
        would on a Mac."""
        if self.order and self.order[0] is not win:
            self.click_global(win.drag_point())

    def key(self, char, keycode=0, modifiers=0, up=False):
        msg = ((keycode & 0xFF) << 8) | (char & 0xFF)
        self.post(keyUp if up else keyDown, msg, self.mouse, modifiers)

    def next_event(self, mask):
        """Takes the first queued event that `mask` accepts, or None."""
        for i, ev in enumerate(self.events):
            if mask & (1 << ev[0]):
                return self.events.pop(i)
        return None
