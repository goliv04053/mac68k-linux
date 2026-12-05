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

from . import classic, settings, shortcut, toolbox  # noqa: E402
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
        self.top = 0                    # Mac rows hidden at the top (the menu bar)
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

    def set_top(self, rows):
        """Hides the top `rows` of the Mac screen (the Mac's menu bar, when
        the program's menus are in GNOME's menu bar)."""
        self.top = rows
        self.set_size_request(classic.SCREEN_W * self.scale, (classic.SCREEN_H - rows) * self.scale)
        self.queue_resize()

    def _origin(self):
        """Where the Mac's (0, 0) is in the widget."""
        s = self.scale
        return ((self.get_width() - classic.SCREEN_W * s) // 2,
                (self.get_height() - (classic.SCREEN_H - self.top) * s) // 2 - self.top * s)

    def _move(self, x, y):
        ox, oy = self._origin()
        h = int((x - ox) // self.scale)
        v = int((y - oy) // self.scale)
        h = max(0, min(classic.SCREEN_W - 1, h))
        v = max(self.top, min(classic.SCREEN_H - 1, v))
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
        snap.push_clip(Graphene.Rect().init(ox, oy + self.top * s, classic.SCREEN_W * s,
                                            (classic.SCREEN_H - self.top) * s))
        rect = Graphene.Rect().init(ox, oy, classic.SCREEN_W * s, classic.SCREEN_H * s)
        snap.append_scaled_texture(self.texture, Gsk.ScalingFilter.NEAREST, rect)
        snap.pop()


class MacApp(Adw.Application):
    """The mac68k app. The first time, it asks for the ROM of a Mac the
    user owns (dropped on the window or picked with the GNOME file
    chooser), keeps it as the default, and from then on boots it straight
    away. The ROM is never part of mac68k: it stays on the user's computer.
    """

    def __init__(self, scale=2, rom=None, disks=(), launch=None, app_id=None, folders=()):
        super().__init__(application_id=app_id or APP_ID)
        self.scale = scale
        self.disks = list(disks)
        self.folders = list(folders)
        self.launch = launch
        self.forced_rom = rom
        self.mac = None
        self.timer = None
        self.connect("activate", self._activate)
        self.connect("shutdown", lambda app: self._stop())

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
        # the running program's menus, read from the Mac (app view only)
        self.menubar = Gtk.PopoverMenuBar.new_from_model(None)
        self.menubar.set_visible(False)
        self.mac_actions = Gio.SimpleActionGroup()
        win.insert_action_group("mac", self.mac_actions)
        self.menu_key = None
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        box.append(header)
        box.append(self.menubar)
        box.append(self.toasts)
        self.toasts.set_vexpand(True)
        win.set_content(box)

        drop = Gtk.DropTarget.new(Gio.File, Gdk.DragAction.COPY)
        drop.connect("drop", lambda t, f, x, y: self._use_file(f.get_path()) or True)
        win.add_controller(drop)

        for name, cb in (("choose-rom", lambda *a: self._choose()),
                         ("forget-rom", lambda *a: self._forget()),
                         ("about", lambda *a: self._about()),
                         ("create-shortcut", lambda *a: self._create_shortcut()),
                         ("insert-folder", lambda *a: self._choose_folder())):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", cb)
            self.add_action(act)
        self.lookup_action("forget-rom").set_enabled(False)
        self.lookup_action("create-shortcut").set_enabled(False)
        self.lookup_action("insert-folder").set_enabled(False)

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
        program = Gio.Menu()
        program.append("Inserir pasta como disco…", "app.insert-folder")
        program.append("Criar atalho no GNOME", "app.create-shortcut")
        menu.append_section(None, program)
        about = Gio.Menu()
        about.append("Sobre o mac68k", "app.about")
        menu.append_section(None, about)
        act = Gio.SimpleAction.new_stateful("show-desktop", None, GLib.Variant.new_boolean(True))
        act.connect("change-state", self._show_desktop)
        self.add_action(act)
        return Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu principal")

    def _show_desktop(self, act, value):
        """The whole Mac screen with its own menu bar, or (with --abrir)
        just the program, its menus in GNOME's menu bar."""
        act.set_state(value)
        desktop = value.get_boolean()
        if self.stack.get_child_by_name("mac"):
            self.stack.set_visible_child_name("mac")
            self.view.set_top(0 if desktop or self.mac is None else self.mac.m.r16(toolbox.MBarHeight))
        self.menubar.set_visible(not desktop)
        self.menu_key = None

    def _refresh_menus(self):
        """Rebuilds GNOME's menu bar when the program's menus changed."""
        menus = toolbox.menus(self.mac.m)
        if menus == self.menu_key:
            return
        self.menu_key = menus
        app_name = self.launch.rpartition(":")[2] if self.launch else "Mac"
        model = Gio.Menu()
        for menu_id, title, on, items in menus:
            sub = Gio.Menu()
            section = Gio.Menu()
            for index, item in enumerate(items, 1):
                if item is None:
                    if section.get_n_items():
                        sub.append_section(None, section)
                    section = Gio.Menu()
                    continue
                text, enabled, key, checked = item
                name = "i%d_%d" % (menu_id & 0xFFFF, index)
                act = self.mac_actions.lookup_action(name)
                if act is None:
                    act = Gio.SimpleAction.new(name, None)
                    act.connect("activate", lambda a, p, mi=menu_id, it=index: self._choose_menu(mi, it))
                    self.mac_actions.add_action(act)
                act.set_enabled(enabled and on)
                entry = Gio.MenuItem.new(("✓ " if checked else "") + text, "mac." + name)
                if key:
                    keyval = Gdk.unicode_to_keyval(ord(key.lower()))
                    entry.set_attribute_value("accel", GLib.Variant.new_string(
                        "<Control>" + (Gdk.keyval_name(keyval) or key)))
                section.append_item(entry)
            if section.get_n_items():
                sub.append_section(None, section)
            if not items:
                # a palette or other menu GNOME can't show: use it on the Mac
                sub.append("Usar no Desktop do Mac", "app.show-desktop")
            model.append_submenu(app_name if title == "\uf8ff" else title, sub)
        self.menubar.set_menu_model(model)

    def _create_shortcut(self):
        mac = self.mac
        if mac is None or not self.launch:
            return
        name = self.launch.rpartition(":")[2]
        try:
            shortcut.create(name, self.disks, self.launch, mac.app_icon, folders=self.folders)
        except OSError as e:
            self._toast("Não deu para criar o atalho: %s" % e.strerror)
            return
        self._toast("Pronto: %s está no menu de aplicativos do GNOME" % name)

    def _choose_menu(self, menu_id, item):
        if self.mac is not None:
            self.mac.choose_menu(menu_id, item)
        self.view.grab_focus()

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

    def _choose_folder(self):
        dialog = Gtk.FileDialog(title="Inserir uma pasta como disco do Mac", modal=True)

        def done(d, res):
            try:
                gfile = d.select_folder_finish(res)
            except GLib.Error:
                return                              # cancelled
            if gfile is not None:
                self._use_file(gfile.get_path())

        dialog.select_folder(self.win, None, done)

    def _insert_folder(self, path):
        """A Linux folder becomes a Mac disk; what the Mac writes on it goes
        back to the folder."""
        try:
            ok = self.mac.insert_folder(path)
        except RuntimeError as e:                  # machfs missing
            self._toast(str(e)[:1].upper() + str(e)[1:])
            return
        except OSError as e:
            self._toast("Não deu para ler a pasta: %s" % e.strerror)
            return
        if ok:
            self.folders.append(path)
        self._toast(("Pasta “%s” inserida como disco" if ok else "Não há mais drives livres para “%s”")
                    % os.path.basename(os.path.abspath(path)))

    def _use_file(self, path):
        if not path:
            self._toast("Esse arquivo não está numa pasta local")
            return
        if self.mac is not None and os.path.isdir(path):
            self._insert_folder(path)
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
            self.mac = classic.Classic(rom, disks=self.disks, launch=self.launch, folders=self.folders)
        except (classic.BootError, RuntimeError) as e:
            self._toast(str(e)[:1].upper() + str(e)[1:])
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
        if self.launch:
            # until the program is up, a GNOME "opening" page, not the Finder
            old = self.stack.get_child_by_name("opening")
            if old is not None:
                self.stack.remove(old)
            name = self.launch.rpartition(":")[2]
            page = Adw.StatusPage(title="Abrindo %s…" % name, description="Ligando o Mac")
            spinner = Gtk.Spinner(spinning=True, halign=Gtk.Align.CENTER)
            spinner.set_size_request(32, 32)
            page.set_child(spinner)
            self.stack.add_named(page, "opening")
            self.stack.set_visible_child_name("opening")
        else:
            self.stack.set_visible_child_name("mac")
        self.model = rom.model or rom.family_name or "Mac"
        self.title.set_title(self.model)
        self.title.set_subtitle("Desktop do Mac")
        if self.launch:
            self.title.set_title(self.launch.rpartition(":")[2])
            self.title.set_subtitle("Abrindo…")
        self.launch_state = None
        self.launched_tick = None
        self.lookup_action("show-desktop").set_state(GLib.Variant.new_boolean(True))
        self.menubar.set_visible(False)
        self.lookup_action("forget-rom").set_enabled(self.forced_rom is None)
        self.lookup_action("insert-folder").set_enabled(True)
        self.view.grab_focus()
        self.start = time.monotonic()
        self.ticks = 0
        self.screen_lo = None
        self.timer = GLib.timeout_add(16, self._frame)

    def _stop(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = None
        if self.mac is not None:
            self.mac.sync_folders()            # the last writes go to the folders
        self.mac = None
        if hasattr(self, "win"):
            self.lookup_action("insert-folder").set_enabled(False)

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
                self.launched_tick = self.ticks
            elif mac.launch_state == "failed":
                self._toast("Não deu para abrir %s (erro %d do Mac)" % (self.launch, mac.launch_error))
                self.stack.set_visible_child_name("mac")
                self.title.set_subtitle("Desktop do Mac")
            elif mac.launch_state == "quit":
                # the program was the point of this window: it closes with it
                self._stop()
                self.quit()
                return False
        if self.launched_tick is not None and self.ticks - self.launched_tick > 90:
            # the program has had 1.5 s to draw: show it, its menus in GNOME
            self.launched_tick = None
            self.lookup_action("show-desktop").change_state(GLib.Variant.new_boolean(False))
        if self.launch and mac.app_icon is not None:
            self.lookup_action("create-shortcut").set_enabled(mac.launch_state == "launched")
        if self.menubar.get_visible() and self.ticks % 30 < n:
            self._refresh_menus()
        base = mac.screen_base
        if 0 < base < classic.RAM_SIZE:
            lo = base & ~0xFFF
            hi = (base + classic.SCREEN_ROWBYTES * classic.SCREEN_H + 0xFFF) & ~0xFFF
            if self.screen_lo != lo or mac.m.take_dirty(lo, hi):
                self.screen_lo = lo
                self.view.update()
        return True


def run_app(scale=2, rom=None, disks=(), launch=None, app_id=None, folders=()):
    """Opens mac68k: with `rom` (a Rom), boots it this time only; without,
    boots the default ROM or asks for one. `disks` are disk image files to
    insert (a startup disk among them boots instead of the ROM's System).
    `folders` are Linux folders inserted as disks. `launch`
    ("Disk:Folder:App") opens that program without the Finder, and the app
    ends when the program quits."""
    # on X11 GNOME matches windows to the .desktop file by WM_CLASS, which
    # GTK takes from the program name; on Wayland by the application id
    GLib.set_prgname(app_id or APP_ID)
    return MacApp(scale, rom, disks, launch, app_id, folders).run([sys.argv[0]])
