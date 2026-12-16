#!/usr/bin/env python3
"""Render README screenshots of every robot mood from synthetic data.

Usage: python3 tools/render_previews.py [out_dir]   (default: docs/)
Runs against a throwaway config dir, so your real settings are untouched.
Needs a display (X11 or Wayland) because it builds the GTK window offscreen.
"""
import math
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
tmp = tempfile.mkdtemp(prefix="altruist-bot-preview-")
os.environ["XDG_CONFIG_HOME"] = os.path.join(tmp, "cfg")
os.environ["XDG_DATA_HOME"] = os.path.join(tmp, "data")

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
import cairo  # noqa: E402
from gi.repository import GLib  # noqa: E402

from altruist_bot import app, sources, theme  # noqa: E402

out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "docs")
os.makedirs(out, exist_ok=True)

w = app.BotWindow()
w.srcs = [sources.LocalSource("192.168.1.50", "Backyard Altruist")]
w.cfg["active"] = 0
if w.poll_id:
    GLib.source_remove(w.poll_id)
w.fetching = False
now = time.time()
base = {"signal": -52, "humidity": 64, "temperature": 18.5, "pressure": 1012.4,
        "noise": 48, "noise_max": 61}
w.meta = {"health": {"Uptime": "3 days, 4 hours", "Robonomics Map": "OK",
                     "Robonomics Datalog": "OK"}}
hist = []
for i in range(90):
    v = dict(base, pm25=4 + 2 * math.sin(i / 8), pm10=8 + 3 * math.sin(i / 6),
             temperature=18 + math.sin(i / 20) * 2, pressure=1014 - i * 0.03,
             noise=46 + 8 * math.sin(i / 3))
    v["aqi"] = sources.compute_aqi(v["pm25"], v["pm10"])
    hist.append((now - 3 * 3600 + i * 120, v))
w.history[w.src.key] = hist
w.night = False
w.update_night = lambda force=False: None

cases = [("good", dict(base, pm25=3, pm10=6)),
         ("moderate", dict(base, pm25=20, pm10=30)),
         ("sensitive", dict(base, pm25=45, pm10=60, temperature=33)),
         ("unhealthy", dict(base, pm25=90, pm10=120, noise=78, noise_max=88)),
         ("very-unhealthy", dict(base, pm25=180, pm10=300, temperature=-6)),
         ("hazardous", dict(base, pm25=300, pm10=500))]
W, H = app.BASE_W, app.BASE_H
sheet = cairo.ImageSurface(cairo.FORMAT_ARGB32, W * 2, H * 3)
sc = cairo.Context(sheet)
for i, (name, v) in enumerate(cases):
    v["aqi"] = sources.compute_aqi(v["pm25"], v["pm10"])
    w.vals, w.last_ok, w.fails = v, now - 12, 0
    w.robot = app.Robot()
    w.robot.next_action = 1e9          # deterministic: no random idle actions
    st = w.robot_state()
    for k in range(80):
        w.robot.step(0.05, st)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    w.on_draw(None, cairo.Context(surf))
    surf.write_to_png(os.path.join(out, f"mood-{name}.png"))
    sc.set_source_surface(surf, (i % 2) * W, (i // 2) * H)
    sc.paint()
sheet.write_to_png(os.path.join(out, "moods.png"))

# color skins and AQI scales
looks = [dict(skin=k) for k in theme.SKINS] + [
    dict(skin="silver", aqi_scale="colorblind"),
    dict(skin="retro", aqi_scale="neon", face=[0.4, 1, 0.5]),
    dict(skin="bubblegum", aqi_scale="pastel")]
SW, SH = W // 2, H // 2
sheet = cairo.ImageSurface(cairo.FORMAT_ARGB32, SW * 4, SH * 3)
sc = cairo.Context(sheet)
for i, look in enumerate(looks):
    theme.apply_palette(look)
    v = dict(base, pm25=[3, 20, 45, 90][i % 4], pm10=30)
    v["aqi"] = sources.compute_aqi(v["pm25"], v["pm10"])
    w.vals, w.last_ok, w.fails = v, now - 12, 0
    w.robot = app.Robot()
    w.robot.next_action = 1e9
    st = w.robot_state()
    for k in range(60):
        w.robot.step(0.05, st)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    w.on_draw(None, cairo.Context(surf))
    sc.save()
    sc.translate((i % 4) * SW, (i // 4) * SH)
    sc.scale(0.5, 0.5)
    sc.set_source_surface(surf, 0, 0)
    sc.paint()
    sc.restore()
sheet.write_to_png(os.path.join(out, "skins.png"))
theme.apply_palette()
print("wrote previews to", out)
