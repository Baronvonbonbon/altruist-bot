"""Cairo-drawn animated robot whose mood follows the air."""

import math
import random

from . import theme

TAU = math.tau


def rrect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -TAU / 4, 0)
    cr.arc(x + w - r, y + h - r, r, 0, TAU / 4)
    cr.arc(x + r, y + h - r, r, TAU / 4, TAU / 2)
    cr.arc(x + r, y + r, r, TAU / 2, 3 * TAU / 4)
    cr.close_path()


class Robot:
    """Holds per-robot animation state (particles, blink timing)."""

    def __init__(self):
        self.next_blink = 2.0
        self.blink_until = 0.0
        self.puffs = []      # cough puffs: [x, y, age]
        self.flakes = []     # snowflakes: [x, y, speed]
        self.next_puff = 3.0
        self.wave_at = 4.0

    # --------------------------------------------------------------- update
    def step(self, t, dt, st):
        if t > self.next_blink:
            self.blink_until = t + 0.14
            self.next_blink = t + random.uniform(2.5, 5.5)
        lvl = st["level"]
        if lvl >= 3 and t > self.next_puff:
            self.puffs.append([0.0, 0.0, 0.0])
            self.next_puff = t + random.uniform(1.2, 2.8) / (lvl - 1)
        for p in self.puffs:
            p[2] += dt
        self.puffs = [p for p in self.puffs if p[2] < 2.0]
        temp = st.get("temperature")
        if temp is not None and temp < 2:
            rate = min(1.0, (2 - temp) / 12) * 0.25
            if random.random() < rate:
                self.flakes.append([random.uniform(-95, 95), -120, random.uniform(18, 34)])
        for f in self.flakes:
            f[1] += f[2] * dt
        self.flakes = [f for f in self.flakes if f[1] < 110]

    # ----------------------------------------------------------------- draw
    def draw(self, cr, cx, cy, s, t, st):
        """Draw robot centered at (cx, cy); s = scale (1.0 ~ 200px tall)."""
        lvl = st["level"]
        col = st["color"]
        offline = st.get("offline")
        temp = st.get("temperature")
        noise = st.get("noise")

        cr.save()
        cr.translate(cx, cy)
        cr.scale(s, s)

        # snow behind robot
        for x, y, _ in self.flakes:
            cr.set_source_rgba(0.85, 0.92, 1.0, 0.75)
            self._flake(cr, x, y, 3.2)

        speed = 1.0 if lvl < 3 else 0.55
        bob = 0 if offline else math.sin(t * 2.2 * speed) * 4
        shiver = 0
        if temp is not None and temp < 0 and not offline:
            shiver = math.sin(t * 55) * min(1.6, -temp / 8)

        # ground shadow
        cr.save()
        cr.translate(0, 96)
        cr.scale(1, 0.22)
        cr.arc(0, 0, 58 - bob, 0, TAU)
        cr.restore()
        cr.set_source_rgba(0, 0, 0, 0.28)
        cr.fill()

        cr.translate(shiver, bob)

        # noise: sound waves left/right
        if noise is not None and noise >= 60 and not offline:
            n = 1 + int((noise - 60) / 7)
            ncol = theme.color_for("noise", noise)
            for side in (-1, 1):
                for i in range(min(n, 3)):
                    ph = (t * 1.6 + i * 0.33) % 1.0
                    cr.set_source_rgba(*ncol, 0.75 * (1 - ph))
                    cr.set_line_width(3)
                    r = 16 + ph * 26
                    cr.arc(side * 74, -40, r,
                           (-0.25 if side > 0 else 0.75) * TAU / 2 + (0 if side > 0 else 0),
                           (0.25 if side > 0 else 1.25) * TAU / 2)
                    cr.stroke()

        self._arms(cr, t, st)
        self._body(cr, t, st)
        self._head(cr, t, st)

        # cough puffs from mouth area
        for p in self.puffs:
            a = p[2]
            px = 18 + a * 30 + math.sin(a * 5) * 4
            py = -30 - a * 38
            cr.set_source_rgba(0.6, 0.6, 0.62, max(0, 0.55 * (1 - a / 2)))
            for dx, dy, r in ((0, 0, 7), (6, -3, 6), (-5, -4, 5)):
                cr.arc(px + dx + 0 * a, py + dy, r * (0.6 + a * 0.5), 0, TAU)
                cr.fill()

        # sleeping Zzz
        if offline:
            for i in range(3):
                ph = (t * 0.5 + i / 3) % 1
                cr.set_source_rgba(0.8, 0.85, 0.95, 1 - ph)
                cr.select_font_face("Sans", 0, 1)
                cr.set_font_size(12 + ph * 10)
                cr.move_to(48 + ph * 22, -100 - ph * 40)
                cr.show_text("z")

        # alert bubble
        if st.get("alarm") and int(t * 3) % 2 == 0:
            cr.set_source_rgba(*theme.RED, 0.95)
            cr.arc(-64, -112, 15, 0, TAU)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            cr.select_font_face("Sans", 0, 1)
            cr.set_font_size(22)
            cr.move_to(-70, -104)
            cr.show_text("!")

        cr.restore()

    def _flake(self, cr, x, y, r):
        cr.set_line_width(1.2)
        for i in range(3):
            a = i * TAU / 6
            cr.move_to(x - math.cos(a) * r, y - math.sin(a) * r)
            cr.line_to(x + math.cos(a) * r, y + math.sin(a) * r)
        cr.stroke()

    def _metal(self, cr, y0, y1, tint=None):
        import cairo
        g = cairo.LinearGradient(0, y0, 0, y1)
        top, bot = (0.86, 0.90, 0.95), (0.58, 0.64, 0.74)
        if tint:  # frost/heat tint
            top = theme.lerp(top, tint, 0.35)
            bot = theme.lerp(bot, tint, 0.25)
        g.add_color_stop_rgb(0, *top)
        g.add_color_stop_rgb(1, *bot)
        cr.set_source(g)

    def _tint(self, st):
        temp = st.get("temperature")
        if temp is None:
            return None
        if temp < 0:
            return (0.70, 0.85, 1.0)
        if temp > 30:
            return (1.0, 0.65, 0.45)
        return None

    def _arms(self, cr, t, st):
        lvl = st["level"]
        offline = st.get("offline")
        cr.set_line_cap(1)  # round
        for side in (-1, 1):
            sx, sy = side * 42, 22
            if offline:
                ang = 0.15
            elif lvl <= 0 and side == 1 and (t % 9) < 1.6:
                ang = -2.3 + math.sin(t * 12) * 0.45      # waving hello
            elif lvl >= 4:
                ang = -1.9 if side == 1 else 0.3        # hand over mouth
            elif lvl >= 3:
                ang = 0.05
            else:
                ang = 0.45 + math.sin(t * 2.2 + side) * 0.08
            ex = sx + side * math.sin(abs(ang)) * 34 * (1 if ang > 0 else 0.55)
            ey = sy + math.cos(ang) * 34
            if lvl >= 4 and side == 1 and not offline:
                ex, ey = 26, -26
            cr.set_source_rgb(0.45, 0.50, 0.60)
            cr.set_line_width(9)
            cr.move_to(sx, sy)
            cr.line_to(ex, ey)
            cr.stroke()
            cr.set_source_rgb(0.80, 0.84, 0.90)
            cr.arc(ex, ey, 7, 0, TAU)
            cr.fill()

    def _body(self, cr, t, st):
        col = st["color"]
        # neck
        cr.set_source_rgb(0.45, 0.50, 0.60)
        cr.rectangle(-9, 2, 18, 12)
        cr.fill()
        # torso
        rrect(cr, -44, 10, 88, 74, 18)
        self._metal(cr, 10, 84, self._tint(st))
        cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, 0.25)
        cr.set_line_width(1.5)
        cr.stroke()
        # chest panel: equalizer bars driven by noise level
        rrect(cr, -30, 24, 60, 36, 7)
        cr.set_source_rgb(0.08, 0.10, 0.15)
        cr.fill()
        noise = st.get("noise")
        amp = 0.15 if noise is None or st.get("offline") else min(1.0, max(0.1, (noise - 30) / 50))
        ncol = theme.color_for("noise", noise) if noise is not None else theme.GREY
        for i in range(7):
            h = 4 + 26 * amp * (0.55 + 0.45 * math.sin(t * (5 + i * 1.7) + i * 1.3))
            cr.set_source_rgba(*ncol, 0.9)
            rrect(cr, -26 + i * 7.6, 57 - h, 5, h, 1.5)
            cr.fill()
        # belly status light in AQI color
        pulse = 0.5 + 0.5 * math.sin(t * 3)
        cr.set_source_rgba(*col, 0.6 + 0.4 * pulse)
        cr.arc(0, 72, 4.5, 0, TAU)
        cr.fill()
        # feet
        for side in (-1, 1):
            rrect(cr, side * 26 - 13, 82, 26, 12, 6)
            cr.set_source_rgb(0.40, 0.45, 0.55)
            cr.fill()

    def _head(self, cr, t, st):
        import cairo
        lvl = st["level"]
        col = st["color"]
        offline = st.get("offline")
        fetching = st.get("fetching")

        # antenna
        cr.set_source_rgb(0.45, 0.50, 0.60)
        cr.set_line_width(3)
        sway = math.sin(t * 1.7) * 5
        cr.move_to(0, -96)
        cr.curve_to(0, -106, sway, -110, sway, -118)
        cr.stroke()
        bx, by = sway, -122
        if fetching:
            glow_col, pulse = (1, 1, 1), 0.5 + 0.5 * math.sin(t * 14)
        elif st.get("alarm"):
            glow_col, pulse = theme.RED, 0.5 + 0.5 * math.sin(t * 10)
        else:
            glow_col, pulse = col, 0.5 + 0.5 * math.sin(t * 2.5)
        g = cairo.RadialGradient(bx, by, 0, bx, by, 18)
        g.add_color_stop_rgba(0, *glow_col, 0.55 * pulse)
        g.add_color_stop_rgba(1, *glow_col, 0)
        cr.set_source(g)
        cr.arc(bx, by, 18, 0, TAU)
        cr.fill()
        cr.set_source_rgb(*glow_col)
        cr.arc(bx, by, 6, 0, TAU)
        cr.fill()

        # ears
        for side in (-1, 1):
            rrect(cr, side * 72 - 7, -62, 14, 30, 5)
            cr.set_source_rgb(0.45, 0.50, 0.60)
            cr.fill()

        # head shell
        rrect(cr, -68, -98, 136, 96, 26)
        self._metal(cr, -98, -2, self._tint(st))
        cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, 0.25)
        cr.set_line_width(1.5)
        cr.stroke()

        # frost cap when freezing
        temp = st.get("temperature")
        if temp is not None and temp < 0:
            cr.set_source_rgba(0.95, 0.98, 1.0, 0.9)
            cr.move_to(-50, -97)
            for i in range(11):
                x = -50 + i * 10
                cr.line_to(x, -97 + (5 if i % 2 else 1))
            cr.line_to(50, -97)
            cr.close_path()
            cr.fill()

        # screen
        rrect(cr, -56, -86, 112, 72, 16)
        flash = lvl >= 5 and int(t * 2) % 2 == 0 and not offline
        cr.set_source_rgb(0.25, 0.05, 0.08) if flash else cr.set_source_rgb(0.06, 0.08, 0.13)
        cr.fill_preserve()
        g = cairo.LinearGradient(0, -86, 0, -14)
        g.add_color_stop_rgba(0, 1, 1, 1, 0.07)
        g.add_color_stop_rgba(0.5, 1, 1, 1, 0.0)
        cr.set_source(g)
        cr.fill()

        face = theme.GREY if offline else col
        cr.set_source_rgb(*face)
        cr.set_line_width(4.5)
        cr.set_line_cap(1)
        self._face(cr, t, st, face)

        # sweat drop when hot
        if temp is not None and temp > 29 and not offline:
            ph = (t * 0.45) % 1
            cr.set_source_rgba(0.45, 0.75, 1.0, 1 - ph * 0.6)
            x, y = 60, -80 + ph * 40
            cr.move_to(x, y - 9)
            cr.curve_to(x + 6, y - 1, x + 6, y + 5, x, y + 5)
            cr.curve_to(x - 6, y + 5, x - 6, y - 1, x, y - 9)
            cr.fill()

    def _face(self, cr, t, st, face):
        lvl = st["level"]
        offline = st.get("offline")
        blink = t < self.blink_until
        look = math.sin(t * 0.37) * 5
        ey = -56
        exs = (-24, 24)

        if offline or lvl < 0 and offline:
            for ex in exs:
                cr.move_to(ex - 10, ey + 2)
                cr.line_to(ex + 10, ey + 2)
            cr.stroke()
            cr.move_to(-8, -30)
            cr.line_to(8, -30)
            cr.stroke()
            return

        if st.get("fetching") and lvl < 0:
            for i in range(3):
                a = 0.4 + 0.6 * abs(math.sin(t * 4 + i))
                cr.set_source_rgba(*face, a)
                cr.arc(-16 + i * 16, -50, 5, 0, TAU)
                cr.fill()
            return

        # eyes
        if lvl == 0:  # happy ^ ^
            for ex in exs:
                cr.arc(ex + look * 0.3, ey + 6, 11, TAU / 2 + 0.3, TAU - 0.3)
                cr.stroke()
        elif lvl >= 5:  # X X
            for ex in exs:
                cr.move_to(ex - 8, ey - 8); cr.line_to(ex + 8, ey + 8)
                cr.move_to(ex + 8, ey - 8); cr.line_to(ex - 8, ey + 8)
            cr.stroke()
        elif lvl == 4:  # > <
            for ex, d in ((exs[0], 1), (exs[1], -1)):
                cr.move_to(ex - 8 * d, ey - 8)
                cr.line_to(ex + 8 * d, ey)
                cr.line_to(ex - 8 * d, ey + 8)
            cr.stroke()
        else:
            for ex in exs:
                if blink:
                    cr.move_to(ex - 9, ey); cr.line_to(ex + 9, ey); cr.stroke()
                else:
                    cr.arc(ex + look, ey, 9, 0, TAU)
                    cr.fill()
                    cr.set_source_rgba(1, 1, 1, 0.85)
                    cr.arc(ex + look + 3, ey - 3, 2.6, 0, TAU)
                    cr.fill()
                    cr.set_source_rgb(*face)
            if lvl >= 2:  # brows
                tilt = 5 if lvl == 2 else 8
                cr.set_line_width(3.5)
                cr.move_to(exs[0] - 11, ey - 15 - (0 if lvl == 2 else tilt))
                cr.line_to(exs[0] + 9, ey - 15 + (0 if lvl == 2 else -tilt) + tilt)
                cr.move_to(exs[1] + 11, ey - 15 - tilt)
                cr.line_to(exs[1] - 9, ey - 15)
                cr.stroke()
                cr.set_line_width(4.5)

        # mouth / mask
        my = -30
        if lvl == 0:
            cr.arc(0, my - 8, 16, 0.25, TAU / 2 - 0.25)
            cr.stroke()
            cr.set_source_rgba(1.0, 0.45, 0.55, 0.45)  # blush
            for ex in exs:
                cr.arc(ex * 1.45, my - 8, 6, 0, TAU)
                cr.fill()
        elif lvl < 0:  # no PM data yet: small curious "o"
            cr.arc(0, my - 4, 4, 0, TAU)
            cr.stroke()
        elif lvl == 1:
            cr.arc(0, my - 10, 11, 0.5, TAU / 2 - 0.5)
            cr.stroke()
        elif lvl == 2:
            cr.move_to(-11, my); cr.line_to(11, my)
            cr.stroke()
        elif lvl == 3:
            cr.move_to(-14, my)
            for i in range(1, 5):
                cr.line_to(-14 + i * 7, my + (-4 if i % 2 else 3))
            cr.stroke()
        else:  # mask
            rrect(cr, -24, my - 12, 48, 22, 8)
            cr.set_source_rgb(0.86, 0.90, 0.95)
            cr.fill()
            cr.set_source_rgba(0.55, 0.6, 0.7, 1)
            cr.set_line_width(1.5)
            for dy in (-5, 0, 5):
                cr.move_to(-16, my + dy - 1); cr.line_to(16, my + dy - 1)
            cr.stroke()
            cr.set_source_rgb(*face)
            cr.set_line_width(4.5)
