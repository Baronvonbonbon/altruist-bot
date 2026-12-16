"""Optional tray / status icon showing the AQI number in its color.

Tries XApp.StatusIcon (Cinnamon, MATE, Xfce with xapp) first, then Ayatana
AppIndicator (GNOME with the AppIndicator extension, KDE, Budgie...). If neither
is available, `Tray.create()` returns None and the app works without a tray.
"""

import math
import os

import cairo
import gi
from gi.repository import GLib, Gtk

from . import theme

APP = "altruist-bot"
CACHE = os.path.join(GLib.get_user_cache_dir(), APP)


def icon_path(rgb, offline=False):
    """Render (and cache) a 48px robot-head icon tinted with the AQI color."""
    hexs = lambda c: "".join(f"{int(x * 255):02x}" for x in c)   # noqa: E731
    skin = "".join(hexs(theme.PAL[k]) for k in ("body", "trim", "screen"))
    key = ("off" if offline else hexs(rgb)) + "-" + skin
    path = os.path.join(CACHE, f"tray-{key}.png")
    if os.path.exists(path):
        return path
    os.makedirs(CACHE, exist_ok=True)
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, 48, 48)
    cr = cairo.Context(s)
    col = (0.55, 0.6, 0.68) if offline else rgb
    cr.set_source_rgb(*col)                       # antenna
    cr.arc(24, 6, 4, 0, math.tau)
    cr.fill()
    cr.set_source_rgb(*theme.PAL["trim"])
    cr.rectangle(23, 8, 2, 6)
    cr.fill()
    _rr(cr, 4, 13, 40, 31, 9)                     # head
    cr.set_source_rgb(*theme.PAL["body"])
    cr.fill()
    _rr(cr, 8, 17, 32, 23, 6)                     # screen
    cr.set_source_rgb(*theme.PAL["screen"])
    cr.fill()
    cr.set_source_rgb(*(theme.PAL["face"] or col) if not offline else col)   # eyes
    for x in (17, 31):
        cr.arc(x, 27, 3.6, 0, math.tau)
        cr.fill()
    cr.set_line_width(2.2)
    cr.arc(24, 30, 5, 0.4, math.pi - 0.4)
    cr.stroke()
    s.write_to_png(path)
    return path


def _rr(cr, x, y, w, h, r):
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


class Tray:
    """Thin wrapper; `on_toggle()` shows/hides the robot, `menu_fn()` builds a Gtk.Menu."""

    def __init__(self, kind, impl, on_toggle, menu_fn):
        self.kind, self.impl = kind, impl
        self.on_toggle, self.menu_fn = on_toggle, menu_fn
        self._last = None

    @classmethod
    def create(cls, on_toggle, menu_fn):
        try:
            gi.require_version("XApp", "1.0")
            from gi.repository import XApp
            if XApp.StatusIcon.any_monitors():
                icon = XApp.StatusIcon()
                icon.set_name(APP)
                t = cls("xapp", icon, on_toggle, menu_fn)
                icon.connect("activate", lambda *_: on_toggle())
                icon.connect("button-release-event", t._xapp_release)
                icon.set_visible(True)
                return t
        except (ValueError, ImportError, AttributeError):
            pass
        try:
            gi.require_version("AyatanaAppIndicator3", "0.1")
            from gi.repository import AyatanaAppIndicator3 as AI
            ind = AI.Indicator.new(APP, "weather-few-clouds",
                                   AI.IndicatorCategory.APPLICATION_STATUS)
            ind.set_status(AI.IndicatorStatus.ACTIVE)
            t = cls("ayatana", ind, on_toggle, menu_fn)
            t._refresh_menu()
            return t
        except (ValueError, ImportError, AttributeError):
            return None

    def _xapp_release(self, icon, x, y, button, time, pos):
        if button == 3:
            menu = self.menu_fn()
            menu.show_all()
            icon.popup_menu(menu, x, y, button, time, pos)

    def _refresh_menu(self):
        menu = self.menu_fn()
        menu.show_all()
        self.impl.set_menu(menu)
        # middle-click on the indicator toggles the robot
        first = menu.get_children()[0] if menu.get_children() else None
        if first is not None:
            self.impl.set_secondary_activate_target(first)

    def update(self, aqi, rgb, tooltip, offline=False, visible_robot=True):
        label = "" if aqi is None else str(aqi)
        state = (label, rgb, tooltip, offline, visible_robot)
        if state == self._last:
            return
        self._last = state
        path = icon_path(rgb, offline)
        if self.kind == "xapp":
            self.impl.set_icon_name(path)
            self.impl.set_label(label)
            self.impl.set_tooltip_text(tooltip)
        else:
            self.impl.set_icon_full(path, tooltip)
            self.impl.set_label(label, "000")
            self.impl.set_title(tooltip)
            self._refresh_menu()

    def update_skin(self):
        """Colors changed: force the next update() to redraw the icon."""
        self._last = None

    def set_visible(self, on):
        if self.kind == "xapp":
            self.impl.set_visible(on)
        else:
            from gi.repository import AyatanaAppIndicator3 as AI
            self.impl.set_status(AI.IndicatorStatus.ACTIVE if on else AI.IndicatorStatus.PASSIVE)
