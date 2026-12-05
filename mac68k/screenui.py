"""The mac68k app window, and the whole Mac screen in it ("Desktop do Mac").

This is the first way a booted ROM shows up on Linux, and later the
fallback for programs that draw straight onto the screen. The Mac runs in
real time (one 60 Hz tick of CPU cycles per frame); the mouse is absolute,
so the Mac's cursor follows the Linux pointer, which is hidden over the
screen; keys go in as ADB key codes, Ctrl as Command and Alt as Option.
"""

import os
import sys
import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Graphene, Gsk, Gtk  # noqa: E402

from . import classic, settings  # noqa: E402
from .disks import is_disk_image  # noqa: E402
from .rom import RomError  # noqa: E402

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


class MacApp(Adw.Application):
    """The mac68k app. The first time, it asks for the ROM of a Mac the
    user owns (dropped on the window or picked with the GNOME file
    chooser), keeps it as the default, and from then on boots it straight
    away. The ROM is never part of mac68k: it stays on the user's computer.
    """

    def __init__(self, scale=2, rom=None, disks=(), launch=None):
        super().__init__(application_id=APP_ID)
        self.scale = scale
        self.disks = list(disks)
        self.launch = launch
        self.forced_rom = rom
        self.mac = None
        self.timer = None
        self.connect("activate", self._activate)

    # -- window -----------------------------------------------------------------------------
    def _activate(self, app):
        if self.get_active_window():
            self.get_active_window().present()
            return
        self.win = win = Adw.ApplicationWindow(application=app, title="mac68k")
        win.set_default_size(classic.SCREEN_W * self.scale + 24, classic.SCREEN_H * self.scale + 72)
        self.title = Adw.WindowTitle(title="mac68k")
        header = Adw.HeaderBar()
        header.set_title_widget(self.title)
        header.pack_end(self._menu_button())
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._welcome(), "welcome")
        self.toasts = Adw.ToastOverlay(child=self.stack)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(header)
        box.append(self.toasts)
        self.toasts.set_vexpand(True)
        win.set_content(box)

        drop = Gtk.DropTarget.new(Gio.File, Gdk.DragAction.COPY)
        drop.connect("drop", lambda t, f, x, y: self._use_file(f.get_path()) or True)
        win.add_controller(drop)

        for name, cb in (("choose-rom", lambda *a: self._choose()),
                         ("forget-rom", lambda *a: self._forget()),
                         ("about", lambda *a: self._about())):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)
        self.lookup_action("forget-rom").set_enabled(False)

        win.present()
        rom = self.forced_rom or settings.default_rom()
        if rom is not None:
            self._boot(rom)

    def _menu_button(self):
        menu = Gio.Menu()
        menu.append("Desktop do Mac", "app.show-desktop")
        roms = Gio.Menu()
        roms.append("Trocar a ROM…", "app.choose-rom")
        roms.append("Esquecer a ROM", "app.forget-rom")
        menu.append_section(None, roms)
        about = Gio.Menu()
        about.append("Sobre o mac68k", "app.about")
        menu.append_section(None, about)
        act = Gio.SimpleAction.new("show-desktop", None)
        act.connect("activate", lambda *a: self.stack.get_child_by_name("mac") and self.stack.set_visible_child_name("mac"))
        self.add_action(act)
        return Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu principal")

    def _welcome(self):
        page = Adw.StatusPage(
            icon_name="computer-symbolic",
            title="Bem-vindo ao mac68k",
            description=("Arraste para cá a ROM de um Mac que você tem (o arquivo da ROM ou um "
                         "ZIP com ROMs), ou escolha o arquivo.\n\nO mac68k confere a ROM, guarda "
                         "uma cópia só neste computador e passa a usá-la sempre. Por enquanto, "
                         "a ROM do Mac Classic.\n\nCom o Mac ligado, arraste para a janela uma "
                         "imagem de disco (disquete ou HD) para inserir o disco."))
        button = Gtk.Button(label="Escolher a ROM…", halign=Gtk.Align.CENTER)
        button.add_css_class("pill")
        button.add_css_class("suggested-action")
        button.set_action_name("app.choose-rom")
        page.set_child(button)
        return page

    def _toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=6))

    # -- the ROM ----------------------------------------------------------------------------
    def _choose(self):
        dialog = Gtk.FileDialog(title="Escolher a ROM do Mac", modal=True)
        filters = Gio.ListStore.new(Gtk.FileFilter)
        f = Gtk.FileFilter(name="ROMs de Mac e arquivos ZIP")
        for pat in ("*.rom", "*.ROM", "*.bin", "*.zip", "*.ZIP"):
            f.add_pattern(pat)
        filters.append(f)
        every = Gtk.FileFilter(name="Todos os arquivos")
        every.add_pattern("*")
        filters.append(every)
        dialog.set_filters(filters)
        dialog.set_default_filter(f)

        def done(d, res):
            try:
                gfile = d.open_finish(res)
            except GLib.Error:
                return                              # cancelled
            if gfile is not None:
                self._use_file(gfile.get_path())

        dialog.open(self.win, None, done)

    def _use_file(self, path):
        if not path:
            self._toast("Esse arquivo não está numa pasta local")
            return
        if self.mac is not None and is_disk_image(path):
            try:
                ok = self.mac.insert_disk(path)
            except OSError as e:
                self._toast("Não deu para abrir o disco: %s" % e.strerror)
                return
            self._toast(("Disco “%s” inserido" if ok else "Não há mais drives livres para “%s”")
                        % os.path.basename(path))
            return
        try:
            r = settings.install_rom(path)
        except RomError as e:
            self._toast(str(e)[:1].upper() + str(e)[1:])
            return
        self._toast("%s guardada como ROM padrão" % (r.model or "ROM"))
        self._boot(r)

    def _forget(self):
        self._stop()
        settings.forget_rom()
        self.forced_rom = None
        old = self.stack.get_child_by_name("mac")
        self.stack.set_visible_child_name("welcome")
        if old is not None:
            self.stack.remove(old)
        self.title.set_title("mac68k")
        self.title.set_subtitle("")
        self.lookup_action("forget-rom").set_enabled(False)
        self._toast("A ROM foi esquecida e a cópia do mac68k, apagada")

    def _about(self):
        about = Adw.AboutDialog(
            application_name="mac68k", application_icon="computer-symbolic",
            developer_name="Claude (Anthropic), a pedido de Gabriel",
            license_type=Gtk.License.GPL_3_0, website="https://github.com/goliv04053/mac68k-linux",
            comments="Programas do Mac clássico (68k) no GNOME, com a ROM de um Mac que você tem.")
        about.add_credit_section("Baseado em", ["Basilisk II (patches de ROM)", "Musashi (CPU 68000)"])
        about.present(self.win)

    # -- the Mac ----------------------------------------------------------------------------
    def _boot(self, rom):
        self._stop()
        try:
            self.mac = classic.Classic(rom, disks=self.disks, launch=self.launch)
        except classic.BootError as e:
            self._toast(str(e))
            return
        except OSError as e:
            self._toast("Não deu para abrir o disco %s: %s" % (e.filename, e.strerror))
            return
        old = self.stack.get_child_by_name("mac")
        if old is not None:
            self.stack.remove(old)
        self.view = ScreenView(self.mac, self.scale)
        self.view.set_vexpand(True)
        self.view.set_hexpand(True)
        self.stack.add_named(self.view, "mac")
        self.stack.set_visible_child_name("mac")
        self.model = rom.model or rom.family_name or "Mac"
        self.title.set_title(self.model)
        self.title.set_subtitle("Desktop do Mac")
        if self.launch:
            self.title.set_title(self.launch.rpartition(":")[2])
            self.title.set_subtitle("Abrindo…")
        self.launch_state = None
        self.lookup_action("forget-rom").set_enabled(self.forced_rom is None)
        self.view.grab_focus()
        self.start = time.monotonic()
        self.ticks = 0
        self.screen_lo = None
        self.timer = GLib.timeout_add(16, self._frame)

    def _stop(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        self.mac = None

    def _frame(self):
        mac = self.mac
        if mac is None:
            return False
        due = int((time.monotonic() - self.start) * 60)
        n = max(1, min(4, due - self.ticks))       # catch up a little, never spiral
        self.ticks = max(self.ticks + n, due - 4)
        try:
            mac.run(classic.TICK_CYCLES * n)
        except classic.BootError as e:
            self._toast("O Mac parou: %s" % e)
            self.timer = None
            return False
        if mac.launch_state != self.launch_state:
            self.launch_state = mac.launch_state
            if mac.launch_state == "launched":
                self.title.set_subtitle(self.model)
            elif mac.launch_state == "failed":
                self._toast("Não deu para abrir %s (erro %d do Mac)" % (self.launch, mac.launch_error))
                self.title.set_subtitle("Desktop do Mac")
            elif mac.launch_state == "quit":
                # the program was the point of this window: it closes with it
                self._stop()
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


def run_app(scale=2, rom=None, disks=(), launch=None):
    """Opens mac68k: with `rom` (a Rom), boots it this time only; without,
    boots the default ROM or asks for one. `disks` are disk image files to
    insert (a startup disk among them boots instead of the ROM's System).
    `launch` ("Disk:Folder:App") opens that program without the Finder, and
    the app ends when the program quits."""
    return MacApp(scale, rom, disks, launch).run([sys.argv[0]])
