"""The Linux side: a GTK4/libadwaita window for each Mac window.

The window bridge (rootless.py) tells this module when the Mac creates,
brings to front, retitles, redraws or disposes of a window; this module
gives it back clicks, keys, the close button and focus changes.
"""

import sys

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk  # noqa: E402

from . import rootless as R  # noqa: E402
from .runner import Runner  # noqa: E402

APP_ID = "io.github.goliv04053.Mac68kLinux"

_GRAY8 = getattr(Gdk.MemoryFormat, "G8", None)


def _texture(win, m):
    data = win.pixels(m)
    if _GRAY8 is not None:
        return Gdk.MemoryTexture.new(win.w, win.h, _GRAY8, GLib.Bytes.new(data), win.w)
    rgb = bytes(b for p in data for b in (p, p, p))
    return Gdk.MemoryTexture.new(win.w, win.h, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(rgb), win.w * 3)


def _modifiers(state):
    mods = 0
    if state & Gdk.ModifierType.CONTROL_MASK:
        mods |= R.cmdKey
    if state & Gdk.ModifierType.SHIFT_MASK:
        mods |= R.shiftKey
    if state & Gdk.ModifierType.ALT_MASK:
        mods |= R.optionKey
    if state & Gdk.ModifierType.LOCK_MASK:
        mods |= R.alphaLock
    return mods


class MacView(Gtk.Widget):
    """The content of one Mac window, drawn pixel for pixel at an integer scale."""

    __gtype_name__ = "Mac68kView"

    def __init__(self, ui, win):
        super().__init__()
        self.ui, self.win = ui, win
        self.texture = None
        self.set_size_request(win.w * ui.scale, win.h * ui.scale)
        self.set_focusable(True)
        click = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        click.connect("pressed", self._pressed)
        click.connect("released", self._released)
        self.add_controller(click)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._motion)
        self.add_controller(motion)

    def _local(self, x, y):
        s = self.ui.scale
        return int(y // s), int(x // s)

    def _pressed(self, gesture, n, x, y):
        v, h = self._local(x, y)
        self.ui.bridge.mouse_down(self.win, v, h, _modifiers(gesture.get_current_event_state()))
        self.ui.kick()

    def _released(self, gesture, n, x, y):
        v, h = self._local(x, y)
        self.ui.bridge.mouse_up(self.win, v, h, _modifiers(gesture.get_current_event_state()))
        self.ui.kick()

    def _motion(self, ctl, x, y):
        v, h = self._local(x, y)
        self.ui.bridge.mouse_moved(self.win, v, h)

    def update(self, m):
        self.texture = _texture(self.win, m)
        self.queue_draw()

    def do_snapshot(self, snap):
        if self.texture is None:
            return
        r = Graphene.Rect()
        r.init(0, 0, self.win.w * self.ui.scale, self.win.h * self.ui.scale)
        snap.append_scaled_texture(self.texture, Gsk.ScalingFilter.NEAREST, r)


class GtkUI:
    def __init__(self, app, scale=2):
        self.app = app
        self.scale = scale
        self.runner = None
        self._kick = 0

    @property
    def bridge(self):
        return self.runner.bridge

    # -- called by the bridge ------------------------------------------------------------------
    def create(self, win):
        w = Adw.Window(application=self.app)
        w.set_resizable(False)
        w.set_title(win.title)
        title = Adw.WindowTitle(title=win.title)
        bar = Adw.HeaderBar()
        bar.set_title_widget(title)
        view = MacView(self, win)
        tv = Adw.ToolbarView()
        tv.add_top_bar(bar)
        tv.set_content(view)
        w.set_content(tv)
        w.connect("close-request", self._close_request, win)
        w.connect("notify::is-active", self._active, win)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._key, win, False)
        keys.connect("key-released", self._key, win, True)
        w.add_controller(keys)
        win.ui = (w, view, title)
        view.update(self.runner.m)
        w.present()

    def present(self, win):
        win.ui[0].present()

    def destroy(self, win):
        win.ui[0].destroy()

    def refresh(self, win):
        win.ui[1].update(self.runner.m)

    def set_title(self, win):
        win.ui[0].set_title(win.title)
        win.ui[2].set_title(win.title)

    def quit(self):
        GLib.idle_add(self.app.quit)

    # -- GTK signals ---------------------------------------------------------------------------
    def _close_request(self, w, win):
        if win.goaway:
            self.bridge.close_clicked(win)
            self.kick()
        return True                      # the Mac decides; DisposeWindow closes it

    def _active(self, w, pspec, win):
        if w.is_active() and win.wptr in self.bridge.windows:
            self.bridge.focused(win)
            self.kick()

    def _key(self, ctl, keyval, keycode, state, win, up):
        cp = Gdk.keyval_to_unicode(keyval)
        if not cp:
            return False
        try:
            ch = chr(cp).encode("mac_roman")[0]
        except UnicodeEncodeError:
            return False
        self.bridge.key(ch, 0, _modifiers(state), up)
        self.kick()
        return True

    # -- the Mac's clock -----------------------------------------------------------------------
    def kick(self):
        """Runs the Mac soon, so a click doesn't wait for the next tick."""
        if not self._kick:
            self._kick = GLib.idle_add(self._run_once)

    def _run_once(self):
        self._kick = 0
        self._tick()
        return GLib.SOURCE_REMOVE

    def _tick(self):
        alive = self.runner.slice()
        if not alive:
            if self.runner.error:
                print("mac68k: o programa parou: %s" % self.runner.error, file=sys.stderr)
            self.app.quit()
        return alive

    def start(self, code):
        self.runner = Runner(code, self)
        GLib.timeout_add(16, self._tick)


def run_program(code, scale=2):
    app = Adw.Application(application_id=APP_ID)
    ui = GtkUI(app, scale)

    def activate(app):
        app.hold()
        ui.start(code)

    app.connect("activate", activate)
    return app.run([sys.argv[0]])
