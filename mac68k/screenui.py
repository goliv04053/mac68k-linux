"""The whole Mac screen in one GNOME window ("tela inteira" mode).

This is the first way a booted ROM shows up on Linux, and later the
fallback for programs that draw straight onto the screen. The Mac runs in
real time (one 60 Hz tick of CPU cycles per frame); the mouse is absolute,
so the Mac's cursor follows the Linux pointer, which is hidden over the
screen; keys go in as ADB key codes, Ctrl as Command and Alt as Option.
"""

import sys
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk  # noqa: E402

from . import classic  # noqa: E402

APP_ID = "io.github.goliv04053.Mac68kLinux"

# Linux evdev key codes (GDK hardware keycode - 8) -> Mac ADB key codes
EVDEV_TO_ADB = {
    1: 0x35,                                                    # Esc
    2: 0x12, 3: 0x13, 4: 0x14, 5: 0x15, 6: 0x17, 7: 0x16,       # 1-6
    8: 0x1A, 9: 0x1C, 10: 0x19, 11: 0x1D,                       # 7-0
    12: 0x1B, 13: 0x18, 14: 0x33, 15: 0x30,                     # - = Backspace Tab
    16: 0x0C, 17: 0x0D, 18: 0x0E, 19: 0x0F, 20: 0x11, 21: 0x10,  # q w e r t y
    22: 0x20, 23: 0x22, 24: 0x1F, 25: 0x23, 26: 0x21, 27: 0x1E,  # u i o p [ ]
    28: 0x24, 29: 0x37,                                         # Return, Ctrl = Command
    30: 0x00, 31: 0x01, 32: 0x02, 33: 0x03, 34: 0x05, 35: 0x04,  # a s d f g h
    36: 0x26, 37: 0x28, 38: 0x25, 39: 0x29, 40: 0x27, 41: 0x32,  # j k l ; ' `
    42: 0x38, 43: 0x2A,                                         # Shift, backslash
    44: 0x06, 45: 0x07, 46: 0x08, 47: 0x09, 48: 0x0B, 49: 0x2D,  # z x c v b n
    50: 0x2E, 51: 0x2B, 52: 0x2F, 53: 0x2C, 54: 0x38,           # m , . / Shift
    56: 0x3A, 57: 0x31, 58: 0x39,                               # Alt = Option, space, Caps
    86: 0x0A, 89: 0x2C,                                         # ABNT2: extra \ and /?
    97: 0x37, 100: 0x3A,                                        # right Ctrl, AltGr
    103: 0x3E, 105: 0x3B, 106: 0x3C, 108: 0x3D,                 # arrows
    111: 0x75,                                                  # Delete (forward)
}

_BYTE_TO_GRAY = [bytes(0 if b >> (7 - i) & 1 else 255 for i in range(8)) for b in range(256)]


def screen_texture(data, w, h):
    gray = b"".join(_BYTE_TO_GRAY[b] for b in data)
    fmt = getattr(Gdk.MemoryFormat, "G8", None)
    if fmt is not None:
        return Gdk.MemoryTexture.new(w, h, fmt, GLib.Bytes.new(gray), w)
    rgb = bytes(v for p in gray for v in (p, p, p))
    return Gdk.MemoryTexture.new(w, h, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(rgb), w * 3)


class ScreenView(Gtk.Widget):
    __gtype_name__ = "Mac68kScreen"

    def __init__(self, mac, scale):
        super().__init__()
        self.mac, self.scale = mac, scale
        self.texture = None
        self.set_size_request(classic.SCREEN_W * scale, classic.SCREEN_H * scale)
        self.set_focusable(True)
        self.set_cursor(Gdk.Cursor.new_from_name("none", None))
        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        click.connect("pressed", lambda g, n, x, y: self._button(x, y, True))
        click.connect("released", lambda g, n, x, y: self._button(x, y, False))
        self.add_controller(click)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda c, x, y: self._move(x, y))
        self.add_controller(motion)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key, True)
        keys.connect("key-released", self._key, False)
        self.add_controller(keys)

    def _origin(self):
        s = self.scale
        return ((self.get_width() - classic.SCREEN_W * s) // 2,
                (self.get_height() - classic.SCREEN_H * s) // 2)

    def _move(self, x, y):
        ox, oy = self._origin()
        h = int((x - ox) // self.scale)
        v = int((y - oy) // self.scale)
        h = max(0, min(classic.SCREEN_W - 1, h))
        v = max(0, min(classic.SCREEN_H - 1, v))
        self.mac.move_mouse(h, v)

    def _button(self, x, y, down):
        self.grab_focus()
        self._move(x, y)
        self.mac.press_mouse(down)

    def _key(self, ctl, keyval, keycode, state, down):
        code = EVDEV_TO_ADB.get(keycode - 8)
        if code is None:
            return False
        self.mac.press_key(code, down)
        return True

    def update(self):
        self.texture = screen_texture(self.mac.screen(), classic.SCREEN_W, classic.SCREEN_H)
        self.queue_draw()

    def do_snapshot(self, snap):
        if self.texture is None:
            return
        s = self.scale
        ox, oy = self._origin()
        rect = Graphene.Rect().init(ox, oy, classic.SCREEN_W * s, classic.SCREEN_H * s)
        snap.append_scaled_texture(self.texture, Gsk.ScalingFilter.NEAREST, rect)


class ScreenApp(Adw.Application):
    def __init__(self, mac, title, scale):
        super().__init__(application_id=APP_ID + ".Tela")
        self.mac, self.title, self.scale = mac, title, scale
        self.connect("activate", self._activate)

    def _activate(self, app):
        win = Adw.ApplicationWindow(application=app)
        win.set_title(self.title)
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=self.title, subtitle="Mac Classic"))
        self.view = ScreenView(self.mac, self.scale)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(header)
        box.append(self.view)
        self.view.set_vexpand(True)
        self.view.set_hexpand(True)
        win.set_content(box)
        win.present()
        self.view.grab_focus()
        self.start = time.monotonic()
        self.ticks = 0
        self.screen_lo = None
        GLib.timeout_add(16, self._frame)

    def _frame(self):
        mac = self.mac
        due = int((time.monotonic() - self.start) * 60)
        n = max(1, min(4, due - self.ticks))       # catch up a little, never spiral
        self.ticks = max(self.ticks + n, due - 4)
        try:
            mac.run(classic.TICK_CYCLES * n)
        except classic.BootError as e:
            print("mac68k:", e, file=sys.stderr)
            self.quit()
            return False
        base = mac.screen_base
        if 0 < base < classic.RAM_SIZE:
            lo = base & ~0xFFF
            hi = (base + classic.SCREEN_ROWBYTES * classic.SCREEN_H + 0xFFF) & ~0xFFF
            if self.screen_lo != lo or mac.m.take_dirty(lo, hi):
                self.screen_lo = lo
                self.view.update()
        return True


def run_rom(rom, scale=2, rom_disk=True):
    mac = classic.Classic(rom, rom_disk=rom_disk)
    title = rom.model or rom.family_name
    return ScreenApp(mac, title, scale).run([sys.argv[0]])
