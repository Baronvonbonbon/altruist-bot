"""Altruist Bot: an animated desktop air-quality robot for Altruist, Robonomics and
Sensor.Community sensors."""

import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from . import __version__, sources, theme  # noqa: E402
from .robot import Robot, rrect  # noqa: E402

APP = "altruist-bot"
CFG_DIR = os.path.join(GLib.get_user_config_dir(), APP)
DATA_DIR = os.path.join(GLib.get_user_data_dir(), APP)
CFG_PATH = os.path.join(CFG_DIR, "config.json")
AUTOSTART = os.path.join(GLib.get_user_config_dir(), "autostart", APP + ".desktop")
RUN_PY = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "run.py"))

DEFAULTS = {
    "sources": [],
    "active": 0,
    "poll_local": 30,
    "poll_public": 300,
    "poll_sc": 150,
    "home": None,       # {"label", "lat", "lon"} used for nearest-sensor search
    "scale": 1.0,
    "panel": True,
    "on_top": True,
    "x": None,
    "y": None,
    "alerts": True,
    "aqi_alert": 100,
    "noise_alert": 75,
    "offline_alert": True,
}

ROWS = [  # key, label, unit, decimals
    ("pm25", "PM2.5", "µg/m³", 1),
    ("pm10", "PM10", "µg/m³", 1),
    ("temperature", "Temp", "°C", 1),
    ("humidity", "Humidity", "%", 0),
    ("pressure", "Pressure", "hPa", 0),
    ("noise", "Noise", "dB", 0),
    ("co2", "CO₂", "ppm", 0),
]

BASE_W, BASE_H, ROBOT_W = 450, 268, 172
HISTORY_SECS = 24 * 3600
SPARK_SECS = 3 * 3600


def load_config():
    cfg = dict(DEFAULTS)
    try:
        with open(CFG_PATH) as f:
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    cfg["active"] = max(0, min(cfg["active"], len(cfg["sources"]) - 1))
    return cfg


def _safe(key):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", key)


def short_uptime(s):
    if not s:
        return "?"
    parts = dict((u[0], int(n)) for n, u in re.findall(r"(\d+)\s*(day|hour|min|s)", s))
    d, h, m = parts.get("d", 0), parts.get("h", 0), parts.get("m", 0)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {m}m"
    return f"{m}m"


def ago(ts):
    if not ts:
        return ""
    s = int(time.time() - ts)
    if s < 60:
        return f"{s}s ago"
    if s < 3600:
        return f"{s // 60}m ago"
    return f"{s // 3600}h ago"


class BotWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="Altruist Bot")
        self.cfg = load_config()
        self.srcs = [sources.source_from_dict(d) for d in self.cfg["sources"]]
        self.robot = Robot()
        self.t0 = time.monotonic()
        self.last_tick = 0.0
        self.vals, self.meta = {}, {}
        self.history = {}
        self.last_ok = 0.0
        self.fails = 0
        self.fetching = False
        self.error = ""
        self.alarm_until = 0.0
        self.armed = {"aqi": True, "noise": True, "offline": True}
        self.poll_id = None
        self._save_pos_id = None

        self.set_decorated(False)
        self.set_app_paintable(True)
        self.set_skip_taskbar_hint(True)
        self.set_skip_pager_hint(True)
        self.set_type_hint(Gdk.WindowTypeHint.UTILITY)
        self.set_keep_above(self.cfg["on_top"])
        self.stick()
        screen = self.get_screen()
        visual = screen.get_rgba_visual()
        self.composited = visual is not None and screen.is_composited()
        if self.composited:
            self.set_visual(visual)

        self.area = Gtk.DrawingArea()
        self.area.connect("draw", self.on_draw)
        self.add(self.area)
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.SCROLL_MASK)
        self.connect("button-press-event", self.on_button)
        self.connect("scroll-event", self.on_scroll)
        self.connect("configure-event", self.on_configure)
        self.connect("destroy", self.on_quit)

        self.apply_size()
        if self.cfg["x"] is not None:
            self.move(self.cfg["x"], self.cfg["y"])
        else:
            geo = Gdk.Display.get_default().get_primary_monitor() or \
                Gdk.Display.get_default().get_monitor(0)
            r = geo.get_workarea()
            w, h = self.get_size()
            self.move(r.x + r.width - w - 24, r.y + 24)

        self.load_history()
        GLib.timeout_add(40, self.tick)
        GLib.timeout_add_seconds(300, self.save_history)
        self.restart_polling()

    # ---------------------------------------------------------------- props
    @property
    def src(self):
        return self.srcs[self.cfg["active"]] if self.srcs else None

    def interval(self):
        kind = self.src.kind if self.src else "local"
        return self.cfg[{"public": "poll_public", "sc": "poll_sc"}.get(kind, "poll_local")]

    def save_config(self):
        self.cfg["sources"] = [s.to_dict() for s in self.srcs]
        os.makedirs(CFG_DIR, exist_ok=True)
        tmp = CFG_PATH + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.cfg, f, indent=2)
        os.replace(tmp, CFG_PATH)

    def apply_size(self):
        s = self.cfg["scale"]
        w = BASE_W if self.cfg["panel"] else ROBOT_W + 8
        self.set_size_request(int(w * s), int(BASE_H * s))
        self.resize(int(w * s), int(BASE_H * s))

    # -------------------------------------------------------------- history
    def _hist_path(self, key):
        return os.path.join(DATA_DIR, _safe(key) + ".json")

    def load_history(self):
        if not self.src:
            return
        key = self.src.key
        if key in self.history:
            return
        try:
            with open(self._hist_path(key)) as f:
                self.history[key] = [tuple(x) for x in json.load(f)]
        except (OSError, ValueError):
            self.history[key] = []

    def save_history(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        cutoff = time.time() - HISTORY_SECS
        for key, h in self.history.items():
            h[:] = [x for x in h if x[0] >= cutoff]
            try:
                with open(self._hist_path(key), "w") as f:
                    json.dump(h, f)
            except OSError:
                pass
        return True

    def series(self, key, secs=SPARK_SECS):
        if not self.src:
            return []
        cutoff = time.time() - secs
        return [(ts, v[key]) for ts, v in self.history.get(self.src.key, [])
                if ts >= cutoff and v.get(key) is not None]

    def trend(self, key):
        s = self.series(key)
        if len(s) < 2 or s[-1][0] - s[0][0] < 3600:
            return None
        return s[-1][1] - s[0][1]

    # -------------------------------------------------------------- polling
    def restart_polling(self):
        if self.poll_id:
            GLib.source_remove(self.poll_id)
        self.poll_id = GLib.timeout_add_seconds(self.interval(), self.refresh)
        self.refresh()

    def refresh(self, *_):
        if self.fetching or not self.src:
            return True
        self.fetching = True
        src = self.src
        threading.Thread(target=self._fetch, args=(src,), daemon=True).start()
        return True

    def _fetch(self, src):
        try:
            vals, meta = src.fetch()
            GLib.idle_add(self.on_data, src, vals, meta, None)
        except Exception as e:  # network, parse, http errors
            GLib.idle_add(self.on_data, src, None, None, str(e) or type(e).__name__)

    def on_data(self, src, vals, meta, err):
        self.fetching = False
        if src is not self.src:
            return False
        now = time.time()
        if err:
            self.fails += 1
            self.error = err
        else:
            self.fails = 0
            self.error = ""
            self.vals, self.meta = vals, meta
            self.last_ok = meta.get("updated") or now
            h = self.history.setdefault(src.key, [])
            if src.kind == "public" and meta.get("history"):
                seen = {x[0] for x in h}
                h.extend(x for x in meta["history"] if x[0] not in seen)
                h.sort(key=lambda x: x[0])
            else:
                h.append((now, vals))
        self.check_alerts()
        return False

    @property
    def offline(self):
        if not self.src:
            return False
        if self.fails >= 2:
            return True
        # public sensors can go quiet while the API is still reachable
        return (self.src.kind != "local" and bool(self.last_ok)
                and time.time() - self.last_ok > max(3 * self.interval(), 1800))

    # --------------------------------------------------------------- alerts
    def notify(self, title, body):
        self.alarm_until = time.monotonic() + 12
        if self.cfg["alerts"] and shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-a", "Altruist Bot", "-i", "weather-fog",
                              title, body])

    def check_alerts(self):
        if not self.src:
            return
        name = self.src.name
        aqi = self.vals.get("aqi")
        lim = self.cfg["aqi_alert"]
        if aqi is not None:
            if aqi >= lim and self.armed["aqi"]:
                self.armed["aqi"] = False
                self.notify(f"{name}: AQI {aqi}", f"Air quality is {sources.aqi_level(aqi)[1].lower()}.")
            elif aqi < lim * 0.85:
                self.armed["aqi"] = True
        noise = self.vals.get("noise")
        lim = self.cfg["noise_alert"]
        if noise is not None:
            if noise >= lim and self.armed["noise"]:
                self.armed["noise"] = False
                self.notify(f"{name}: noise {noise:.0f} dB", f"Above your {lim} dB alert level.")
            elif noise < lim - 5:
                self.armed["noise"] = True
        if self.cfg["offline_alert"]:
            if self.offline and self.armed["offline"] and self.last_ok:
                self.armed["offline"] = False
                self.notify(f"{name} is offline", self.error or "No recent data.")
            elif not self.offline:
                self.armed["offline"] = True

    # ------------------------------------------------------------- drawing
    def tick(self):
        t = time.monotonic() - self.t0
        dt = min(0.1, t - self.last_tick)
        self.last_tick = t
        self.robot.step(t, dt, self.robot_state())
        self.area.queue_draw()
        return True

    def robot_state(self):
        aqi = self.vals.get("aqi")
        lvl, label, col = sources.aqi_level(aqi)
        return {"level": lvl, "label": label, "color": col,
                "temperature": self.vals.get("temperature"),
                "humidity": self.vals.get("humidity"),
                "noise": self.vals.get("noise"),
                "offline": self.offline or (not self.vals and self.fails > 0),
                "fetching": self.fetching,
                "alarm": time.monotonic() < self.alarm_until}

    def on_draw(self, _w, cr):
        s = self.cfg["scale"]
        t = time.monotonic() - self.t0
        st = self.robot_state()
        cr.set_operator(0)  # CLEAR
        cr.paint()
        cr.set_operator(2)  # OVER
        cr.scale(s, s)
        w = BASE_W if self.cfg["panel"] else ROBOT_W + 8
        col = st["color"] if not st["offline"] else theme.GREY

        # backing card
        rrect(cr, 3, 3, w - 6, BASE_H - 6, 22)
        cr.set_source_rgba(0.07, 0.09, 0.13, 0.86 if self.composited else 1)
        cr.fill_preserve()
        glow = 0.35 + 0.2 * math.sin(t * 1.5)
        cr.set_source_rgba(*col, glow)
        cr.set_line_width(2)
        cr.stroke()

        self.robot.draw(cr, ROBOT_W / 2 + 4, 150, 0.74, t, st)
        if not self.cfg["panel"]:
            self._aqi_badge(cr, st)
        else:
            self._panel(cr, st)

    def _text(self, cr, x, y, txt, size, rgb=(0.9, 0.93, 0.97), bold=False, align=0, alpha=1):
        cr.select_font_face("Sans", 0, 1 if bold else 0)
        cr.set_font_size(size)
        ext = cr.text_extents(txt)
        cr.move_to(x - ext.x_advance * align, y)
        cr.set_source_rgba(*rgb, alpha)
        cr.show_text(txt)
        return ext.x_advance

    def _aqi_badge(self, cr, st):
        aqi = self.vals.get("aqi")
        txt = "—" if aqi is None else str(aqi)
        cx = ROBOT_W / 2 + 4
        rrect(cr, cx - 34, 10, 68, 24, 12)
        cr.set_source_rgba(*st["color"], 0.9)
        cr.fill()
        self._text(cr, cx, 28, f"AQI {txt}", 13, (0.05, 0.06, 0.1), True, 0.5)

    def _panel(self, cr, st):
        x0 = ROBOT_W + 6
        x1 = BASE_W - 18
        if not self.src:
            self._text(cr, x0, 60, "Hi! I need a sensor.", 15, bold=True)
            for i, line in enumerate(["Right-click me and choose", "“Find sensors…” to pick one",
                                      "on your network or nearby."]):
                self._text(cr, x0, 92 + i * 18, line, 11, (0.7, 0.75, 0.82))
            return
        dim = 0.45 if st["offline"] else 1.0
        # header
        dot = theme.GREY if st["offline"] else (theme.GOOD if not self.error else theme.ORANGE)
        cr.set_source_rgb(*dot)
        cr.arc(x0 + 5, 25, 4, 0, math.tau)
        cr.fill()
        name = self.src.name if len(self.src.name) <= 22 else self.src.name[:21] + "…"
        self._text(cr, x0 + 14, 29, name, 12.5, bold=True)
        n = len(self.srcs)
        if n > 1:
            self._text(cr, x1, 29, f"{self.cfg['active'] + 1}/{n}", 10, theme.GREY, align=1)
        status = "offline" if st["offline"] else ("updating…" if self.fetching and not self.vals
                                                  else ago(self.last_ok))
        net = "" if self.src.kind == "local" else self.src.network + " · "
        self._text(cr, x0 + 14, 43, net + status, 9.5, theme.GREY)

        # AQI hero
        aqi = self.vals.get("aqi")
        lvl, label, col = sources.aqi_level(aqi)
        adv = self._text(cr, x0, 88, "—" if aqi is None else str(aqi), 40, col, True, alpha=dim)
        self._text(cr, x0 + adv + 8, 68, "US AQI", 9.5, theme.GREY)
        self._text(cr, x0 + adv + 8, 86, label, 13 if len(label) < 14 else 11, col, True, alpha=dim)
        # AQI scale bar with marker
        bx, by, bw = x0, 98, x1 - x0
        for i, (_, _, c) in enumerate(sources.AQI_LEVELS):
            cr.set_source_rgba(*c, 0.85 * dim)
            cr.rectangle(bx + i * bw / 6 + 1, by, bw / 6 - 2, 4)
            cr.fill()
        if aqi is not None:
            edges = [0, 50, 100, 150, 200, 300, 500]
            pos = bw
            for i in range(6):
                if aqi <= edges[i + 1]:
                    pos = (i + (aqi - edges[i]) / (edges[i + 1] - edges[i])) * bw / 6
                    break
            cr.set_source_rgb(1, 1, 1)
            cr.move_to(bx + pos, by - 1)
            cr.line_to(bx + pos - 4, by - 7)
            cr.line_to(bx + pos + 4, by - 7)
            cr.close_path()
            cr.fill()

        # metric rows
        y = 124
        for key, label, unit, dec in ROWS:
            v = self.vals.get(key)
            if v is None:
                continue
            tr = self.trend(key) if key == "pressure" else None
            c = theme.color_for(key, v, tr)
            cr.set_source_rgba(*c, dim)
            cr.arc(x0 + 3, y - 4, 3, 0, math.tau)
            cr.fill()
            self._text(cr, x0 + 11, y, label, 10, (0.7, 0.75, 0.82))
            txt = f"{v:.{dec}f}"
            if key == "noise" and self.vals.get("noise_max") is not None:
                txt += f"/{self.vals['noise_max']:.0f}"
            vx = x0 + 74
            a = self._text(cr, vx, y, txt, 12, c, True, alpha=dim)
            self._text(cr, vx + a + 3, y, unit, 8.5, theme.GREY)
            if tr is not None:  # drawn triangle: toy-font glyphs lack arrows
                ax, ay = vx + a + 34, y - 4
                cr.save()
                cr.translate(ax, ay)
                cr.rotate(-math.pi / 2 if tr > 1 else math.pi / 2 if tr < -1 else 0)
                cr.move_to(4, 0)
                cr.line_to(-3, -4)
                cr.line_to(-3, 4)
                cr.close_path()
                cr.set_source_rgba(*c, dim)
                cr.fill()
                cr.restore()
            self._spark(cr, x1 - 88, y - 12, 88, 13, self.series(key), c, dim)
            y += 19

        # health footer
        self._footer(cr, x0, x1, BASE_H - 16, dim)

        if self.error and not self.vals:
            self._text(cr, x0, 160, self.error[:40], 9.5, theme.ORANGE)

    def _spark(self, cr, x, y, w, h, pts, c, dim):
        if len(pts) < 2:
            return
        t1 = time.time()
        t0 = t1 - SPARK_SECS
        vs = [v for _, v in pts]
        lo, hi = min(vs), max(vs)
        if hi - lo < 1e-6:
            lo, hi = lo - 1, hi + 1
        cr.new_path()
        for i, (ts, v) in enumerate(pts):
            px = x + (ts - t0) / SPARK_SECS * w
            py = y + h - (v - lo) / (hi - lo) * h
            (cr.move_to if i == 0 else cr.line_to)(px, py)
        cr.set_source_rgba(*c, 0.85 * dim)
        cr.set_line_width(1.4)
        cr.set_line_join(1)
        cr.stroke_preserve()
        cr.line_to(x + (pts[-1][0] - t0) / SPARK_SECS * w, y + h)
        cr.line_to(x + (pts[0][0] - t0) / SPARK_SECS * w, y + h)
        cr.close_path()
        cr.set_source_rgba(*c, 0.15 * dim)
        cr.fill()
        lx = x + (pts[-1][0] - t0) / SPARK_SECS * w
        ly = y + h - (pts[-1][1] - lo) / (hi - lo) * h
        cr.set_source_rgba(*c, dim)
        cr.arc(lx, ly, 2, 0, math.tau)
        cr.fill()

    def _footer(self, cr, x0, x1, y, dim):
        cr.set_source_rgba(1, 1, 1, 0.08)
        cr.rectangle(x0, y - 14, x1 - x0, 1)
        cr.fill()
        x = x0
        sig = self.vals.get("signal")
        if sig is not None:
            c = theme.color_for("signal", sig)
            bars = 4 if sig > -60 else 3 if sig > -70 else 2 if sig > -80 else 1
            for i in range(4):
                cr.set_source_rgba(*(c if i < bars else (0.35, 0.38, 0.45)), dim)
                cr.rectangle(x + i * 4, y - 3 - i * 2.5, 3, 3 + i * 2.5)
                cr.fill()
            x += 20
            x += self._text(cr, x, y, f"{sig:.0f} dBm", 9, theme.GREY) + 10
        h = self.meta.get("health") or {}
        if h.get("Uptime"):
            x += self._text(cr, x, y, "up " + short_uptime(h["Uptime"]), 9, theme.GREY) + 10
        for label, key in (("Map", "Robonomics Map"), ("Datalog", "Robonomics Datalog")):
            if key in h:
                ok = h[key].upper() == "OK"
                c = theme.GOOD if ok else theme.RED
                cr.set_source_rgba(*c, dim)
                cr.arc(x + 3, y - 3.5, 3, 0, math.tau)
                cr.fill()
                x += 9 + self._text(cr, x + 9, y, label, 9, c if not ok else theme.GREY) + 8
        geo = self.meta.get("geo") or (None, None)
        home = self.cfg.get("home")
        if self.src.kind != "local" and geo[0] is not None:
            txt = f"{geo[0]:.3f}, {geo[1]:.3f}"
            if home:
                km = sources.haversine_km(home["lat"], home["lon"], geo[0], geo[1])
                txt = f"{km:.0f} km away" if km >= 10 else f"{km:.1f} km away"
            self._text(cr, x, y, txt, 9, theme.GREY)

    # --------------------------------------------------------------- input
    def on_button(self, _w, ev):
        if ev.button == 1 and ev.type == Gdk.EventType._2BUTTON_PRESS:
            self.open_page()
        elif ev.button == 1:
            self.begin_move_drag(1, int(ev.x_root), int(ev.y_root), ev.time)
        elif ev.button == 3:
            self.build_menu().popup_at_pointer(ev)
        return True

    def on_scroll(self, _w, ev):
        d = 0
        if ev.direction == Gdk.ScrollDirection.UP:
            d = -1
        elif ev.direction == Gdk.ScrollDirection.DOWN:
            d = 1
        if d and len(self.srcs) > 1:
            self.switch((self.cfg["active"] + d) % len(self.srcs))
        return True

    def on_configure(self, *_):
        if self._save_pos_id:
            GLib.source_remove(self._save_pos_id)
        self._save_pos_id = GLib.timeout_add(800, self._save_pos)
        return False

    def _save_pos(self):
        self._save_pos_id = None
        self.cfg["x"], self.cfg["y"] = self.get_position()
        self.save_config()
        return False

    def on_quit(self, *_):
        self.save_history()
        try:
            self.save_config()
        except OSError:
            pass
        Gtk.main_quit()

    def switch(self, idx):
        if not self.srcs:
            idx = 0
        self.cfg["active"] = idx
        self.vals, self.meta, self.fails, self.error, self.last_ok = {}, {}, 0, "", 0
        self.fetching = False
        self.armed = {k: True for k in self.armed}
        self.load_history()
        self.save_config()
        self.restart_polling()

    def open_page(self):
        if self.src:
            Gtk.show_uri_on_window(self, self.src.page, Gdk.CURRENT_TIME)

    # ---------------------------------------------------------------- menu
    ICONS = {"local": "📡 ", "public": "🤖 ", "sc": "🌍 "}

    def build_menu(self):
        m = Gtk.Menu()

        def item(label, cb, parent=m, sensitive=True):
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", lambda *_: cb())
            mi.set_sensitive(sensitive)
            parent.append(mi)
            return mi

        def check(label, active, cb, parent=m):
            mi = Gtk.CheckMenuItem(label=label)
            mi.set_active(active)
            mi.connect("toggled", lambda w: cb(w.get_active()))
            parent.append(mi)

        dev = Gtk.Menu()
        group = None
        for i, s in enumerate(self.srcs):
            mi = Gtk.RadioMenuItem.new_with_label_from_widget(group, self.ICONS[s.kind] + s.name)
            group = group or mi
            mi.set_active(i == self.cfg["active"])
            mi.connect("toggled", lambda w, i=i: w.get_active() and i != self.cfg["active"]
                       and self.switch(i))
            dev.append(mi)
        if self.srcs:
            dev.append(Gtk.SeparatorMenuItem())
        item("Find sensors…", self.dlg_finder, dev)
        item("Add local device by IP…", self.dlg_add_local, dev)
        item("Add Robonomics sensor by ID…", self.dlg_add_robonomics, dev)
        item("Rename current…", self.dlg_rename, dev, bool(self.src))
        item("Remove current", self.remove_current, dev, bool(self.src))
        dm = Gtk.MenuItem(label="Sensors")
        dm.set_submenu(dev)
        m.append(dm)

        item("Find sensors…", self.dlg_finder)
        item("Refresh now", self.refresh, sensitive=bool(self.src))
        item("Open sensor page", self.open_page, sensitive=bool(self.src))
        m.append(Gtk.SeparatorMenuItem())

        size = Gtk.Menu()
        for label, sc in (("Small", 0.75), ("Medium", 1.0), ("Large", 1.3)):
            check(label, abs(self.cfg["scale"] - sc) < 0.01,
                  lambda on, sc=sc: on and self.set_opt("scale", sc), size)
        sm = Gtk.MenuItem(label="Size")
        sm.set_submenu(size)
        m.append(sm)
        check("Show details panel", self.cfg["panel"], lambda on: self.set_opt("panel", on))
        check("Always on top", self.cfg["on_top"], lambda on: self.set_opt("on_top", on))
        check("Start on login", os.path.exists(AUTOSTART), self.set_autostart)
        item("Settings…", self.dlg_settings)
        item("About", self.dlg_about)
        m.append(Gtk.SeparatorMenuItem())
        item("Quit", self.destroy)
        m.show_all()
        return m

    def set_opt(self, k, v):
        self.cfg[k] = v
        if k == "on_top":
            self.set_keep_above(v)
        if k in ("scale", "panel"):
            self.apply_size()
        self.save_config()

    def set_autostart(self, on):
        if on:
            os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
            with open(AUTOSTART, "w") as f:
                f.write(desktop_entry(autostart=True))
        elif os.path.exists(AUTOSTART):
            os.remove(AUTOSTART)

    def remove_current(self):
        if not self.srcs:
            return
        del self.srcs[self.cfg["active"]]
        self.switch(max(0, min(self.cfg["active"], len(self.srcs) - 1)))

    def add_source(self, s):
        for i, x in enumerate(self.srcs):
            if x.key == s.key:
                self.switch(i)
                return
        self.srcs.append(s)
        self.switch(len(self.srcs) - 1)

    # ------------------------------------------------------------- dialogs
    def _dialog(self, title, ok="Add"):
        d = Gtk.Dialog(title=title, transient_for=self, modal=True)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, ok, Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        box = d.get_content_area()
        box.set_spacing(8)
        box.set_border_width(12)
        return d, box

    def _entry(self, box, label, text="", placeholder=""):
        box.add(Gtk.Label(label=label, xalign=0))
        e = Gtk.Entry(text=text, activates_default=True, placeholder_text=placeholder)
        box.add(e)
        return e

    def dlg_add_local(self):
        d, box = self._dialog("Add local device")
        host = self._entry(box, "IP address or hostname:", placeholder="192.168.1.50")
        name = self._entry(box, "Name (optional):")
        d.show_all()
        if d.run() == Gtk.ResponseType.OK and host.get_text().strip():
            self.add_source(sources.LocalSource(host.get_text(), name.get_text().strip() or None))
        d.destroy()

    def dlg_add_robonomics(self):
        d, box = self._dialog("Add Robonomics sensor")
        box.add(Gtk.Label(label="Sensor ID from sensors.social (for an Altruist this is\n"
                                "usually its Robonomics address, shown on the device page).",
                          xalign=0))
        sid = self._entry(box, "Sensor ID:")
        name = self._entry(box, "Name (optional):")
        d.show_all()
        if d.run() == Gtk.ResponseType.OK and sid.get_text().strip():
            self.add_source(sources.PublicSource(sid.get_text(), name.get_text().strip() or None))
        d.destroy()

    def dlg_rename(self):
        if not self.src:
            return
        d, box = self._dialog("Rename", "Save")
        name = self._entry(box, "Name:", self.src.name)
        d.show_all()
        if d.run() == Gtk.ResponseType.OK and name.get_text().strip():
            self.src.name = name.get_text().strip()
            self.save_config()
        d.destroy()

    def dlg_finder(self, first_run=False):
        """Find sensors: scans the LAN and searches public networks near a location."""
        d, box = self._dialog("Welcome to Altruist Bot" if first_run else "Find sensors")
        d.set_default_size(860, 540)
        if first_run:
            hello = Gtk.Label(xalign=0, wrap=True)
            hello.set_markup("<b>Pick an air sensor to watch.</b>\nI'm checking your network for "
                             "Altruist / airrohr devices. To use a public sensor instead, enter "
                             "your city or postcode and I'll list the closest ones from the "
                             "Robonomics and Sensor.Community networks.")
            box.add(hello)

        row = Gtk.Box(spacing=6)
        home = self.cfg.get("home") or {}
        place = Gtk.Entry(placeholder_text="City, address or postcode", hexpand=True,
                          text=home.get("query", ""))
        search = Gtk.Button(label="Search")
        locate = Gtk.Button(label="📍 Use my location")
        locate.set_sensitive(_geoclue_available())
        row.add(place)
        row.add(search)
        row.add(locate)
        box.add(row)
        status = Gtk.Label(xalign=0, wrap=True)
        box.add(status)

        # columns: idx, network, name, measures, distance text, seen, km (sort)
        store = Gtk.ListStore(int, str, str, str, str, str, float)
        store.set_sort_column_id(6, Gtk.SortType.ASCENDING)
        tv = Gtk.TreeView(model=store)
        for i, (title, colno) in enumerate([("Network", 1), ("Name", 2), ("Measures", 3),
                                            ("Distance", 4), ("Seen", 5)]):
            col = Gtk.TreeViewColumn(title, Gtk.CellRendererText(), text=colno)
            col.set_resizable(True)
            col.set_sort_column_id(6 if colno == 4 else colno)
            if colno == 3:
                col.set_expand(True)
                col.get_cells()[0].set_property("ellipsize", 3)  # END
            tv.append_column(col)
        sw = Gtk.ScrolledWindow(vexpand=True)
        sw.add(tv)
        box.add(sw)
        name = self._entry(box, "Name (optional):")
        cands = []   # python-side candidates, referenced by idx column
        state = {"lan": "Scanning your network…", "pub": "", "gen": 0}

        def show_status():
            status.set_text("  ".join(x for x in (state["lan"], state["pub"]) if x))

        def add_rows(rows):
            for r in rows:
                cands.append(r)
                km = r.get("km")
                dist = "on your network" if km is None else (
                    f"{km:.1f} km" if km < 10 else f"{km:,.0f} km")
                store.append([len(cands) - 1, r["network"], r["name"], r["detail"], dist,
                              ago(r["ts"]) if r.get("ts") else "now",
                              -1.0 if km is None else km])

        def lan_done(found, err):
            if err:
                state["lan"] = f"Network scan failed: {err}."
            else:
                state["lan"] = (f"Found {len(found)} device(s) on your network."
                                if found else "No devices found on your network.")
                add_rows([{"network": "Local", "name": f["host"],
                           "detail": " · ".join(x for x in ("Altruist/airrohr", f["firmware"]) if x),
                           "km": None, "ts": None, "source": sources.LocalSource(f["host"])}
                          for f in found])
                if found and not tv.get_selection().get_selected()[1]:
                    tv.get_selection().select_path(Gtk.TreePath.new_first())
            show_status()
            return False

        def pub_done(gen, label, rows, errs):
            if gen != state["gen"]:
                return False   # a newer search replaced this one
            for i in range(len(store) - 1, -1, -1):  # keep LAN rows, drop old public ones
                if store[i][1] != "Local":
                    del store[i]
            add_rows(rows)
            msg = f"Showing public sensors near {label.split(',')[0]}."
            if rows and rows[0]["km"] > 50:
                msg += (f" Closest is {rows[0]['km']:,.0f} km away, so its readings may not "
                        "match your air.")
            if not rows:
                msg = "No public sensors found nearby."
            if errs:
                msg += " (" + "; ".join(errs) + ")"
            state["pub"] = msg
            show_status()
            return False

        def bg(fn, *args):
            threading.Thread(target=fn, args=args, daemon=True).start()

        def lan_job():
            try:
                GLib.idle_add(lan_done, sources.discover_lan(), None)
            except Exception as e:
                GLib.idle_add(lan_done, [], str(e))

        def near_job(gen, label, lat, lon):
            try:
                rows, errs = sources.nearby_all(lat, lon)
            except Exception as e:
                rows, errs = [], [str(e)]
            GLib.idle_add(pub_done, gen, label, rows, errs)

        def search_near(label, lat, lon, query=""):
            state["gen"] += 1
            state["pub"] = f"Searching near {label.split(',')[0]}…"
            show_status()
            self.cfg["home"] = {"label": label, "lat": lat, "lon": lon, "query": query}
            self.save_config()
            bg(near_job, state["gen"], label, lat, lon)

        def geocode_job(q):
            try:
                hits = sources.geocode(q)
            except Exception as e:
                hits, err = [], str(e)
            else:
                err = None if hits else f"Couldn't find “{q}”."
            def done():
                if err:
                    state["pub"] = err
                    show_status()
                else:
                    search_near(hits[0][0], hits[0][1], hits[0][2], q)
                return False
            GLib.idle_add(done)

        def on_search(*_):
            q = place.get_text().strip()
            if q:
                state["pub"] = "Looking up location…"
                show_status()
                bg(geocode_job, q)

        def on_locate(*_):
            state["pub"] = "Asking the system for your location…"
            show_status()

            def got(lat, lon, err):
                if err:
                    state["pub"] = f"Location unavailable ({err}). Type a city instead."
                    show_status()
                else:
                    search_near("your location", lat, lon)
            locate_geoclue(got)

        search.connect("clicked", on_search)
        place.connect("activate", on_search)
        place.set_activates_default(False)
        locate.connect("clicked", on_locate)
        tv.connect("row-activated", lambda *_: d.response(Gtk.ResponseType.OK))
        tv.get_selection().connect(
            "changed", lambda sel: (lambda m, it: it and name.set_placeholder_text(m[it][2]))(
                *sel.get_selected()))

        bg(lan_job)
        if home.get("lat") is not None:
            search_near(home.get("label", "saved location"), home["lat"], home["lon"],
                        home.get("query", ""))
        show_status()
        d.show_all()
        while True:
            resp = d.run()
            if resp != Gtk.ResponseType.OK:
                break
            mdl, it = tv.get_selection().get_selected()
            if not it:
                state["pub"] = "Select a sensor in the list first."
                show_status()
                continue
            src = cands[mdl[it][0]]["source"]
            if name.get_text().strip():
                src.name = name.get_text().strip()
            self.add_source(src)
            break
        d.destroy()

    def dlg_settings(self):
        d, box = self._dialog("Altruist Bot settings", "Save")
        grid = Gtk.Grid(column_spacing=12, row_spacing=8)
        box.add(grid)
        spins = {}
        for r, (k, label, lo, hi) in enumerate([
                ("poll_local", "Local device poll interval (s)", 5, 3600),
                ("poll_public", "Robonomics poll interval (s)", 60, 3600),
                ("poll_sc", "Sensor.Community poll interval (s)", 60, 3600),
                ("aqi_alert", "Alert when AQI ≥", 10, 500),
                ("noise_alert", "Alert when noise ≥ (dB)", 30, 130)]):
            grid.attach(Gtk.Label(label=label, xalign=0), 0, r, 1, 1)
            sp = Gtk.SpinButton.new_with_range(lo, hi, 1)
            sp.set_value(self.cfg[k])
            grid.attach(sp, 1, r, 1, 1)
            spins[k] = sp
        n = Gtk.CheckButton(label="Desktop notifications")
        n.set_active(self.cfg["alerts"])
        o = Gtk.CheckButton(label="Alert when a sensor goes offline")
        o.set_active(self.cfg["offline_alert"])
        box.add(n)
        box.add(o)
        d.show_all()
        if d.run() == Gtk.ResponseType.OK:
            for k, sp in spins.items():
                self.cfg[k] = int(sp.get_value())
            self.cfg["alerts"] = n.get_active()
            self.cfg["offline_alert"] = o.get_active()
            self.save_config()
            self.restart_polling()
        d.destroy()

    def dlg_about(self):
        a = Gtk.AboutDialog(transient_for=self, modal=True)
        a.set_program_name("Altruist Bot")
        a.set_version(__version__)
        a.set_comments("An animated desktop robot that shows air quality from Robonomics "
                       "Altruist devices, the Robonomics sensor map and Sensor.Community.")
        a.set_license_type(Gtk.License.MIT_X11)
        a.set_logo_icon_name("weather-few-clouds")
        a.run()
        a.destroy()


_GEOCLUE = None


def _geoclue_available():
    global _GEOCLUE
    if _GEOCLUE is None:
        try:
            gi.require_version("Geoclue", "2.0")
            from gi.repository import Geoclue  # noqa: F401
            _GEOCLUE = True
        except (ValueError, ImportError):
            _GEOCLUE = False
    return _GEOCLUE


def locate_geoclue(callback, timeout=20):
    """Ask GeoClue for a city-level fix. callback(lat, lon, err) on the main loop."""
    from gi.repository import Geoclue
    done = {"v": False}

    def finish(lat, lon, err):
        if not done["v"]:
            done["v"] = True
            callback(lat, lon, err)
        return False

    def ready(_src, res):
        try:
            loc = Geoclue.Simple.new_finish(res).get_location()
            finish(loc.props.latitude, loc.props.longitude, None)
        except Exception as e:
            finish(None, None, getattr(e, "message", None) or str(e))

    Geoclue.Simple.new(APP, Geoclue.AccuracyLevel.CITY, None, ready)
    GLib.timeout_add_seconds(timeout, finish, None, None, "timed out")


def desktop_entry(autostart=False):
    lines = ["[Desktop Entry]", "Type=Application", "Name=Altruist Bot",
             "Comment=Animated air-quality robot for Robonomics Altruist sensors",
             f'Exec="{sys.executable}" "{RUN_PY}"', "Icon=weather-few-clouds",
             "Categories=Utility;", "Terminal=false"]
    if autostart:
        lines += ["X-GNOME-Autostart-enabled=true", "X-GNOME-Autostart-Delay=10"]
    return "\n".join(lines) + "\n"


def main():
    if "--version" in sys.argv:
        print("altruist-bot", __version__)
        return
    if "--install-launcher" in sys.argv:
        p = os.path.join(GLib.get_user_data_dir(), "applications", APP + ".desktop")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(desktop_entry())
        print("installed", p)
        return
    if "--install-autostart" in sys.argv:
        os.makedirs(os.path.dirname(AUTOSTART), exist_ok=True)
        with open(AUTOSTART, "w") as f:
            f.write(desktop_entry(autostart=True))
        print("installed", AUTOSTART)
        return
    win = BotWindow()
    win.show_all()
    if not win.srcs:
        GLib.timeout_add(600, lambda: win.dlg_finder(first_run=True) and False)
    Gtk.main()
