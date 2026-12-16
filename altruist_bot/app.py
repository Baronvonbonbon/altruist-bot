"""Altruist Bot: an animated desktop air-quality robot for Altruist, Robonomics and
Sensor.Community sensors."""

import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from . import __version__, sources, theme  # noqa: E402
from .robot import Robot, rrect  # noqa: E402
from .tray import Tray  # noqa: E402

APP = "altruist-bot"
APP_ID = "io.github.baronvonbonbon.AltruistBot"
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
    "mini": False,          # minimized to a floating head
    "follow": True,         # eyes/head track the cursor when it's near
    "pet": False,           # walk across the screen toward the cursor
    "bubbles": True,        # occasional speech-bubble tips
    "day_night": True,      # sleepy at night (sun position if location known)
    "tray": True,
    "dismiss_hint": False,  # first-dismiss notification already shown
    "appearance": {},       # skin, colors and AQI scale; see theme.apply_palette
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
MINI_W, MINI_H = 100, 94
LOOK_RADIUS = 300      # px: cursor closer than this gets eye contact
PET_NEAR, PET_FAR = 150, 210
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


def sun_elevation(lat, lon, when=None):
    """Approximate solar elevation in degrees (NOAA-style, good to ~1 degree)."""
    t = time.gmtime(when)
    n = t.tm_yday
    b = math.tau * (n - 81) / 364
    eqt = 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)   # minutes
    decl = math.radians(23.44) * math.sin(math.tau * (284 + n) / 365)
    solar = t.tm_hour + t.tm_min / 60 + lon / 15 + eqt / 60
    ha = math.radians((solar - 12) * 15)
    la = math.radians(lat)
    return math.degrees(math.asin(math.sin(la) * math.sin(decl) +
                                  math.cos(la) * math.cos(decl) * math.cos(ha)))


class BotWindow(Gtk.Window):
    def __init__(self, application=None):
        super().__init__(title="Altruist Bot", application=application)
        self.cfg = load_config()
        theme.apply_palette(self.cfg["appearance"])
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
        self.hover = False
        self.hover_btn = None
        self.buttons = []          # (name, x, y, r) in base coords, set while drawing
        self.press = None          # (x_root, y_root, button_name)
        self.dismissed = False
        self.modal = 0
        self.prev_level = None
        self.next_tip = time.monotonic() + random.uniform(25, 60)
        self.tip_used = {}
        self.night = False
        self.night_checked = 0.0
        self.look = None
        self.last_near = 0.0
        self.walk_dir = 0
        self.pet_pos = None
        self.tray = None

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
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK |
                        Gdk.EventMask.POINTER_MOTION_MASK | Gdk.EventMask.SCROLL_MASK |
                        Gdk.EventMask.ENTER_NOTIFY_MASK | Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.connect("button-press-event", self.on_button)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("enter-notify-event", lambda *_: self._set_hover(True))
        self.connect("leave-notify-event", self.on_leave)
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
        self.update_night(force=True)
        self.set_tray(self.cfg["tray"])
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

    def layout(self):
        if self.cfg["mini"]:
            return "mini"
        if self.cfg["panel"] and not self.cfg["pet"]:
            return "full"
        return "compact"

    def base_size(self, layout=None):
        layout = layout or self.layout()
        if layout == "mini":
            return MINI_W, MINI_H
        return (BASE_W if layout == "full" else ROBOT_W + 8), BASE_H

    def apply_size(self, old=None):
        """Resize for the current layout. `old` = previous base size, used to keep
        the edge nearest the screen side anchored so the widget doesn't jump."""
        s = self.cfg["scale"]
        w, h = (int(v * s) for v in self.base_size())
        if old and self.get_realized():
            ow, oh = (int(v * s) for v in old)
            x, y = self.get_position()
            mon = self._workarea()
            if x + ow / 2 > mon.x + mon.width / 2:   # right half: keep right edge
                x += ow - w
            self.move(max(mon.x, x), y)
            self.pet_pos = None
        self.set_size_request(w, h)
        self.resize(w, h)

    def _workarea(self):
        disp = Gdk.Display.get_default()
        gw = self.get_window()
        mon = (disp.get_monitor_at_window(gw) if gw else None) or disp.get_primary_monitor() \
            or disp.get_monitor(0)
        return mon.get_workarea()

    def robot_anchor(self):
        """Robot head centre in window pixels (for cursor tracking)."""
        s = self.cfg["scale"]
        if self.layout() == "mini":
            return MINI_W / 2 * s, 46 * s
        return (ROBOT_W / 2 + 4) * s, 112 * s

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
            self.react_to_change(vals)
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

    def react_to_change(self, vals):
        lvl = sources.aqi_level(vals.get("aqi"))[0]
        prev = self.prev_level
        self.prev_level = lvl
        if prev is None or prev < 0 or lvl < 0:
            return
        if lvl > prev:
            self.robot.startle()
            self.robot.say(f"Whoa! AQI {vals['aqi']}", 4)
        elif lvl == 0 and prev >= 2:
            self.robot.celebrate()
            self.robot.say("Fresh air again!", 4)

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
        if self.dismissed:
            self.show_bot()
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
        if self.dismissed:
            return True
        self.track_pointer(dt)
        self.update_night()
        self.maybe_tip()
        self.robot.step(dt, self.robot_state())
        self.area.queue_draw()
        if self.tray and int(t * 2) != int((t - dt) * 2):
            self.update_tray()
        return True

    def track_pointer(self, dt):
        self.look = None
        try:
            _scr, px, py = Gdk.Display.get_default().get_default_seat().get_pointer() \
                .get_position()
        except Exception:
            return
        wx, wy = self.get_position()
        ax, ay = self.robot_anchor()
        dx, dy = px - (wx + ax), py - (wy + ay)
        dist = math.hypot(dx, dy)
        now = time.monotonic()
        if self.cfg["follow"] and dist < LOOK_RADIUS * max(0.8, self.cfg["scale"]):
            self.look = (max(-1, min(1, dx / 160)), max(-1, min(1, dy / 160)))
            if now - self.last_near > 60 and not self.robot.action and random.random() < 0.5:
                self.robot.do("wave" if self.robot_state()["level"] <= 1 else "nod")
            self.last_near = now
        # pet mode: walk toward the cursor, stop a little way off
        self.walk_dir = 0
        if not self.cfg["pet"] or self.modal or self.press:
            self.pet_pos = None
            return
        if self.pet_pos is None:
            self.pet_pos = [float(wx), float(wy)]
        far = PET_FAR if not getattr(self, "_walking", False) else PET_NEAR
        if dist > far and self.robot_state()["level"] < 5:
            self._walking = True
            speed = (150 if self.layout() == "mini" else 120) * dt
            nx = self.pet_pos[0] + dx / dist * speed
            ny = self.pet_pos[1] + dy / dist * speed
            area = self._workarea()
            w, h = self.get_size()
            nx = max(area.x, min(area.x + area.width - w, nx))
            ny = max(area.y, min(area.y + area.height - h, ny))
            self.pet_pos = [nx, ny]
            self.move(int(nx), int(ny))
            self.walk_dir = 1 if dx > 0 else -1
        else:
            self._walking = False

    def robot_state(self):
        aqi = self.vals.get("aqi")
        lvl, label, col = sources.aqi_level(aqi)
        return {"level": lvl, "label": label, "color": col, "aqi": aqi,
                "temperature": self.vals.get("temperature"),
                "humidity": self.vals.get("humidity"),
                "noise": self.vals.get("noise"),
                "offline": self.offline or (not self.vals and self.fails > 0),
                "fetching": self.fetching,
                "alarm": time.monotonic() < self.alarm_until,
                "night": self.night, "mini": self.layout() == "mini",
                "look": self.look, "walking": self.walk_dir}

    # ---------------------------------------------------------- day/night
    def update_night(self, force=False):
        now = time.monotonic()
        if not force and now - self.night_checked < 60:
            return
        self.night_checked = now
        night = False
        if self.cfg["day_night"]:
            home = self.cfg.get("home") or {}
            geo = (home.get("lat"), home.get("lon"))
            if geo[0] is None:
                geo = tuple((self.meta.get("geo") or (None, None)))
            if geo[0] is not None:
                night = sun_elevation(geo[0], geo[1]) < -4
            else:
                h = time.localtime().tm_hour + time.localtime().tm_min / 60
                night = h >= 21.5 or h < 6.5
        if not force and night != self.night:
            if night:
                self.robot.do("yawn")
                self.robot.say("Getting sleepy...", 4)
            else:
                self.robot.do("wake")
                self.robot.say("Good morning!", 4)
        self.night = night

    # -------------------------------------------------------------- tips
    def maybe_tip(self):
        now = time.monotonic()
        if now < self.next_tip:
            return
        self.next_tip = now + random.uniform(150, 360)
        if not self.cfg["bubbles"] or self.layout() == "mini" or self.robot.bubble:
            return
        tips = self.tips()
        fresh = [(k, t) for k, t in tips if now - self.tip_used.get(k, -1e9) > 1800]
        if fresh:
            k, text = random.choice(fresh)
            self.tip_used[k] = now
            self.robot.say(text, 6)

    def tips(self):
        """(key, text) candidates from the current data; short enough for 2 lines."""
        v, out = self.vals, []
        if not self.src:
            return [("setup", "Right-click me to pick a sensor!")]
        if self.offline:
            return [("offline", "Can't reach my sensor...")]
        aqi = v.get("aqi")
        lvl = sources.aqi_level(aqi)[0]
        if lvl == 0:
            out += [("good1", "Great air! Open a window?"), ("good2", f"AQI {aqi}. Breathing easy!")]
        elif lvl == 1:
            out.append(("mod", f"AQI {aqi}: it's okay-ish."))
        elif lvl >= 2:
            out += [("bad1", "Maybe keep windows shut."), ("bad2", f"AQI {aqi}. Take it easy!")]
        pm = self.series("pm25", 3600)
        if len(pm) > 3 and pm[-1][1] - pm[0][1] > 5:
            out.append(("pmup", "PM2.5 is rising..."))
        tr = self.trend("pressure")
        if tr is not None and tr < -3:
            out.append(("storm", "Pressure dropping. Storm?"))
        t = v.get("temperature")
        if t is not None:
            if t < 0:
                out.append(("cold", f"Brr! {t:.0f}°C out there."))
            elif t > 30:
                out.append(("hot", f"Phew, {t:.0f}°C! Stay cool."))
        h = v.get("humidity")
        if h is not None:
            if h < 30:
                out.append(("dry", "So dry. Drink water!"))
            elif h > 85:
                out.append(("damp", f"Humid! {h:.0f}% RH."))
        n = v.get("noise")
        if n is not None and n > 70:
            out.append(("loud", f"So loud! {n:.0f} dB"))
        if self.night:
            out.append(("night", "It's late. Zzz..."))
        return out

    def on_draw(self, _w, cr):
        s = self.cfg["scale"]
        t = time.monotonic() - self.t0
        st = self.robot_state()
        cr.set_operator(0)  # CLEAR
        cr.paint()
        cr.set_operator(2)  # OVER
        cr.scale(s, s)
        layout = self.layout()
        w, h = self.base_size(layout)
        col = st["color"] if not st["offline"] else theme.GREY
        night_dim = 0.88 if self.night else 1.0

        if layout == "mini":
            if not self.composited:
                rrect(cr, 2, 2, w - 4, h - 4, 18)
                cr.set_source_rgb(*theme.PAL["card"])
                cr.fill()
            self.robot.draw(cr, w / 2, 84, 0.6, st)
        else:
            rrect(cr, 3, 3, w - 6, h - 6, 22)
            bg = theme.PAL["card_night" if self.night else "card"]
            cr.set_source_rgba(*bg, 0.86 if self.composited else 1)
            cr.fill_preserve()
            glow = (0.35 + 0.2 * math.sin(t * 1.5)) * night_dim
            cr.set_source_rgba(*col, glow)
            cr.set_line_width(2)
            cr.stroke()
            self.robot.draw(cr, ROBOT_W / 2 + 4, 150, 0.74, st)
            if layout == "compact":
                if not self.robot.bubble:
                    self._aqi_badge(cr, st)
            else:
                self._panel(cr, st)
            self._bubble(cr, w if layout == "compact" else ROBOT_W + 8)
        self._controls(cr, w, layout)

    def _bubble(self, cr, room):
        b = self.robot.bubble_state()
        if not b:
            return
        text, alpha = b
        cr.select_font_face("Sans", 0, 1)
        cr.set_font_size(10.5)
        right = room - (52 if self.hover else 6)       # keep clear of hover buttons
        maxw = min(150, right - 8 - 18)
        lines, cur = [], ""
        for wd in text.split():                        # wrap by measured width
            trial = f"{cur} {wd}".strip()
            if cur and cr.text_extents(trial).x_advance > maxw:
                lines.append(cur)
                cur = wd
            else:
                cur = trial
        lines = (lines + [cur])[:3]
        tw = max(cr.text_extents(x).x_advance for x in lines)
        bw, bh = tw + 18, 14 * len(lines) + 10
        cx = ROBOT_W / 2 + 4
        bx = max(8, min(right - bw, cx - bw / 2 + 14))
        by = 8 + (1 - alpha) * 4
        rrect(cr, bx, by, bw, bh, 9)
        cr.move_to(cx + 4, by + bh)
        cr.line_to(cx - 2, by + bh + 8)
        cr.line_to(cx + 12, by + bh)
        cr.set_source_rgba(0.96, 0.97, 1.0, 0.95 * alpha)
        cr.fill()
        cr.set_source_rgba(0.08, 0.1, 0.15, alpha)
        for i, ln in enumerate(lines):
            cr.move_to(bx + 9, by + 17 + i * 14)
            cr.show_text(ln)

    def _controls(self, cr, w, layout):
        """Hover buttons: minimize/expand and dismiss."""
        self.buttons = []
        if not self.hover:
            return
        if layout == "mini":
            spec = [("expand", 12, 12), ("dismiss", w - 12, 12)]
        else:
            spec = [("minimize", w - 40, 18), ("dismiss", w - 18, 18)]
        for name, x, y in spec:
            r = 8.5 if layout != "mini" else 7.5
            self.buttons.append((name, x, y, r + 3))
            hot = self.hover_btn == name
            cr.arc(x, y, r, 0, math.tau)
            bg = (0.85, 0.3, 0.3) if hot and name == "dismiss" else \
                (0.35, 0.4, 0.5) if hot else (0.18, 0.2, 0.26)
            cr.set_source_rgba(*bg, 0.95)
            cr.fill_preserve()
            cr.set_source_rgba(1, 1, 1, 0.25)
            cr.set_line_width(1)
            cr.stroke()
            cr.set_source_rgb(0.92, 0.94, 0.98)
            cr.set_line_width(1.8)
            cr.set_line_cap(1)
            g = r * 0.45
            if name == "dismiss":
                cr.move_to(x - g, y - g); cr.line_to(x + g, y + g)
                cr.move_to(x + g, y - g); cr.line_to(x - g, y + g)
            elif name == "minimize":
                cr.move_to(x - g, y); cr.line_to(x + g, y)
            else:  # expand
                cr.move_to(x - g, y); cr.line_to(x + g, y)
                cr.move_to(x, y - g); cr.line_to(x, y + g)
            cr.stroke()

    def _text(self, cr, x, y, txt, size, rgb=None, bold=False, align=0, alpha=1):
        cr.select_font_face("Sans", 0, 1 if bold else 0)
        cr.set_font_size(size)
        ext = cr.text_extents(txt)
        cr.move_to(x - ext.x_advance * align, y)
        cr.set_source_rgba(*(theme.ink(rgb) if rgb else theme.PAL["text"]), alpha)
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
                self._text(cr, x0, 92 + i * 18, line, 11, theme.PAL["label"])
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
            self._text(cr, x1, 43, f"{self.cfg['active'] + 1}/{n}", 9.5, theme.GREY, align=1)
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
            cr.set_source_rgb(*theme.PAL["text"])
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
            self._text(cr, x0 + 11, y, label, 10, theme.PAL["label"])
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
        c = theme.ink(c)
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
        cr.set_source_rgba(*theme.PAL["text"], 0.1)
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
    def _btn_at(self, ex, ey):
        s = self.cfg["scale"]
        for name, x, y, r in self.buttons:
            if math.hypot(ex / s - x, ey / s - y) <= r:
                return name
        return None

    def _set_hover(self, on):
        self.hover = on
        return False

    def on_leave(self, _w, ev):
        if ev.detail != Gdk.NotifyType.INFERIOR:
            self.hover = False
            self.hover_btn = None
        return False

    def on_motion(self, _w, ev):
        self.hover = True
        self.hover_btn = self._btn_at(ev.x, ev.y)
        if self.press and not self.press[2]:
            if math.hypot(ev.x_root - self.press[0], ev.y_root - self.press[1]) > 5:
                self.press = None
                self.pet_pos = None
                self.begin_move_drag(1, int(ev.x_root), int(ev.y_root), ev.time)
        return True

    def on_button(self, _w, ev):
        if ev.type == Gdk.EventType._2BUTTON_PRESS and ev.button == 1:
            if self.layout() != "mini" and not self._btn_at(ev.x, ev.y):
                self.open_page()
            return True
        if ev.button == 1:
            self.press = (ev.x_root, ev.y_root, self._btn_at(ev.x, ev.y))
        elif ev.button == 3:
            self.build_menu().popup_at_pointer(ev)
        return True

    def on_release(self, _w, ev):
        if ev.button != 1 or not self.press:
            return True
        btn = self.press[2]
        self.press = None
        if btn and btn == self._btn_at(ev.x, ev.y):
            {"minimize": self.minimize, "expand": self.expand,
             "dismiss": self.dismiss}[btn]()
        elif not btn:
            if self.layout() == "mini":
                self.expand()
            elif ev.x / self.cfg["scale"] < ROBOT_W + 4:
                self.robot.poke()
        return True

    # --------------------------------------------------- window states
    def minimize(self):
        if not self.cfg["mini"]:
            old = self.base_size()
            self.cfg["mini"] = True
            self.apply_size(old)
            self.save_config()

    def expand(self):
        if self.cfg["mini"]:
            old = self.base_size()
            self.cfg["mini"] = False
            self.apply_size(old)
            self.save_config()
            self.robot.do("hop")

    def dismiss(self):
        self.dismissed = True
        self.hover = False
        self.hide()
        self.update_tray()
        if not self.cfg["dismiss_hint"]:
            self.cfg["dismiss_hint"] = True
            self.save_config()
            where = "tray icon or app menu" if self.tray else "app menu"
            if shutil.which("notify-send"):
                subprocess.Popen(["notify-send", "-a", "Altruist Bot", "-i", "weather-few-clouds",
                                  "Altruist Bot is still watching",
                                  f"I'll pop back if there's an alert. Open me again from the "
                                  f"{where}."])

    def show_bot(self):
        self.dismissed = False
        self.show_all()
        self.present()
        if self.cfg["x"] is not None:
            self.move(self.cfg["x"], self.cfg["y"])
        self.robot.do("hop")
        self.update_tray()

    def toggle_visible(self):
        self.show_bot() if self.dismissed else self.dismiss()

    # ---------------------------------------------------------------- tray
    def set_tray(self, on):
        self.cfg["tray"] = on
        if on and not self.tray:
            self.tray = Tray.create(self.toggle_visible, self.build_tray_menu)
            self.update_tray()
        elif self.tray:
            self.tray.set_visible(on)
            if on:
                self.update_tray()

    def update_tray(self):
        if not self.tray or not self.cfg["tray"]:
            return
        aqi = self.vals.get("aqi")
        lvl, label, col = sources.aqi_level(aqi)
        name = self.src.name if self.src else "No sensor"
        tip = f"{name}: AQI {aqi} ({label})" if aqi is not None else f"{name}: no data yet"
        self.tray.update(aqi, col, tip, offline=self.offline, visible_robot=not self.dismissed)

    def build_tray_menu(self):
        m = Gtk.Menu()
        for label, cb in ((("Show robot" if self.dismissed else "Hide robot"), self.toggle_visible),
                          (("Expand" if self.cfg["mini"] else "Minimize"),
                           lambda: self.expand() if self.cfg["mini"] else self.minimize()),
                          ("Refresh now", self.refresh),
                          ("Find sensors…", self.dlg_finder),
                          ("Settings…", self.dlg_settings),
                          ("Quit", self.destroy)):
            mi = Gtk.MenuItem(label=label)
            mi.connect("activate", lambda _w, cb=cb: cb())
            m.append(mi)
        return m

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
        app = self.get_application()
        if app:
            app.quit()
        else:
            Gtk.main_quit()

    def switch(self, idx):
        if not self.srcs:
            idx = 0
        self.cfg["active"] = idx
        self.prev_level = None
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

        if self.cfg["mini"]:
            item("Expand", self.expand)
        else:
            item("Minimize", self.minimize)
        item("Hide (returns on alerts)", self.dismiss)
        m.append(Gtk.SeparatorMenuItem())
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
        beh = Gtk.Menu()
        check("Eyes follow the cursor", self.cfg["follow"], lambda on: self.set_opt("follow", on), beh)
        check("Pet mode: walk to the cursor", self.cfg["pet"], lambda on: self.set_opt("pet", on),
              beh)
        check("Speech bubbles", self.cfg["bubbles"], lambda on: self.set_opt("bubbles", on), beh)
        check("Day/night mode", self.cfg["day_night"], lambda on: self.set_opt("day_night", on),
              beh)
        check("Tray icon", self.cfg["tray"], lambda on: self.set_opt("tray", on), beh)
        bm = Gtk.MenuItem(label="Behavior")
        bm.set_submenu(beh)
        m.append(bm)
        check("Always on top", self.cfg["on_top"], lambda on: self.set_opt("on_top", on))
        check("Start on login", os.path.exists(AUTOSTART), self.set_autostart)
        item("Colors…", self.dlg_colors)
        item("Settings…", self.dlg_settings)
        item("About", self.dlg_about)
        m.append(Gtk.SeparatorMenuItem())
        item("Quit", self.destroy)
        m.show_all()
        return m

    def set_opt(self, k, v):
        old = self.base_size()
        self.cfg[k] = v
        if k == "on_top":
            self.set_keep_above(v)
        if k in ("scale", "panel", "pet"):
            self.apply_size(old if k != "scale" else None)
        if k == "day_night":
            self.update_night(force=True)
        if k == "tray":
            self.set_tray(v)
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
        self._track_modal(d)
        d.add_buttons("Cancel", Gtk.ResponseType.CANCEL, ok, Gtk.ResponseType.OK)
        d.set_default_response(Gtk.ResponseType.OK)
        box = d.get_content_area()
        box.set_spacing(8)
        box.set_border_width(12)
        return d, box

    def _track_modal(self, d):
        """Pause pet-mode walking while a dialog is open."""
        self.modal += 1
        d.connect("destroy", lambda *_: setattr(self, "modal", max(0, self.modal - 1)))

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

    def dlg_colors(self):
        """Pick a robot skin and AQI scale, or any individual color, with live preview."""
        before = json.loads(json.dumps(self.cfg["appearance"]))
        look = json.loads(json.dumps(before))
        d, box = self._dialog("Altruist Bot colors", "Save")
        d.add_button("Reset", 1)
        busy = [False]               # suppress feedback while filling widgets

        def rgba(c):
            return Gdk.RGBA(c[0], c[1], c[2], 1)

        def tup(btn):
            c = btn.get_rgba()
            return [round(c.red, 3), round(c.green, 3), round(c.blue, 3)]

        def preview():
            theme.apply_palette(look)
            self.tray and self.tray.update_skin()
            self.update_tray()
            self.area.queue_draw()

        def combo(options, active):
            cb = Gtk.ComboBoxText()
            for key, (label, _) in options.items():
                cb.append(key, label)
            cb.append("custom", "Custom")
            cb.set_active_id(active)
            return cb

        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        box.add(grid)
        row = [0]

        def heading(text):
            lb = Gtk.Label(xalign=0)
            lb.set_markup(f"<b>{text}</b>")
            grid.attach(lb, 0, row[0], 2, 1)
            row[0] += 1

        def labeled(text, widget):
            grid.attach(Gtk.Label(label=text, xalign=0), 0, row[0], 1, 1)
            grid.attach(widget, 1, row[0], 1, 1)
            row[0] += 1

        heading("Robot")
        skin = combo(theme.SKINS, look.get("skin", "silver") if not any(
            look.get(k) for k in theme.SKIN_KEYS) else "custom")
        labeled("Style", skin)
        parts = {}
        for key, text in (("body", "Body"), ("trim", "Arms, ears and antenna"),
                          ("screen", "Face screen"), ("card", "Panel background")):
            b = Gtk.ColorButton(rgba=rgba(theme.PAL[key]))
            parts[key] = b
            labeled(text, b)
        face_auto = Gtk.CheckButton(label="Eyes match the AQI color")
        face_auto.set_active(not look.get("face"))
        face = Gtk.ColorButton(rgba=rgba(look.get("face") or (0.45, 0.85, 1.0)))
        face.set_sensitive(bool(look.get("face")))
        fb = Gtk.Box(spacing=8)
        fb.add(face_auto)
        fb.add(face)
        labeled("Eyes and mouth", fb)

        heading("AQI colors")
        scale = combo(theme.AQI_SCALES, "custom" if look.get("aqi_colors")
                      else look.get("aqi_scale", "epa"))
        labeled("Scale", scale)
        levels = []
        for _mx, label, c in sources.AQI_LEVELS:
            b = Gtk.ColorButton(rgba=rgba(c))
            levels.append(b)
            labeled(label, b)
        note = Gtk.Label(xalign=0, wrap=True, max_width_chars=44)
        note.set_markup("<small>The AQI colors also tint the robot's mood, the panel and the "
                        "tray icon.</small>")
        grid.attach(note, 0, row[0], 2, 1)

        def fill():
            busy[0] = True
            for k, b in parts.items():
                b.set_rgba(rgba(theme.PAL[k]))
            for b, (_, _, c) in zip(levels, sources.AQI_LEVELS):
                b.set_rgba(rgba(c))
            busy[0] = False

        def on_skin(cb):
            if busy[0] or cb.get_active_id() == "custom":
                return
            for k in theme.SKIN_KEYS:
                look.pop(k, None)
            look["skin"] = cb.get_active_id()
            preview()
            fill()

        def on_part(_b):
            if busy[0]:
                return
            for k, b in parts.items():
                look[k] = tup(b)
            busy[0] = True
            skin.set_active_id("custom")
            busy[0] = False
            preview()

        def on_face(*_):
            face.set_sensitive(not face_auto.get_active())
            look["face"] = None if face_auto.get_active() else tup(face)
            preview()

        def on_scale(cb):
            if busy[0] or cb.get_active_id() == "custom":
                return
            look.pop("aqi_colors", None)
            look["aqi_scale"] = cb.get_active_id()
            preview()
            fill()

        def on_level(_b):
            if busy[0]:
                return
            look["aqi_colors"] = [tup(b) for b in levels]
            busy[0] = True
            scale.set_active_id("custom")
            busy[0] = False
            preview()

        skin.connect("changed", on_skin)
        scale.connect("changed", on_scale)
        face_auto.connect("toggled", on_face)
        face.connect("color-set", on_face)
        for b in parts.values():
            b.connect("color-set", on_part)
        for b in levels:
            b.connect("color-set", on_level)
        d.show_all()
        while True:
            r = d.run()
            if r == 1:                       # Reset: back to defaults, keep dialog open
                look.clear()
                busy[0] = True
                skin.set_active_id("silver")
                scale.set_active_id("epa")
                face_auto.set_active(True)
                busy[0] = False
                preview()
                fill()
                continue
            break
        if r == Gtk.ResponseType.OK:
            self.cfg["appearance"] = {k: v for k, v in look.items() if v is not None}
            self.save_config()
        else:
            look.clear()
            look.update(before)
            preview()
        d.destroy()

    def dlg_about(self):
        a = Gtk.AboutDialog(transient_for=self, modal=True)
        self._track_modal(a)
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
    app = Gtk.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
    state = {}

    def activate(a):
        win = state.get("win")
        if win:                      # launched again: bring the robot back
            win.show_bot()
            return
        win = state["win"] = BotWindow(application=a)
        a.hold()                     # keep running while dismissed
        win.show_all()
        if not win.srcs:
            GLib.timeout_add(600, lambda: win.dlg_finder(first_run=True) and False)

    app.connect("activate", activate)
    app.run([sys.argv[0]])
