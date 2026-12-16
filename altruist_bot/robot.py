"""Cairo-drawn animated robot whose mood follows the air.

Animation model
---------------
* A private clock (`self.clock`) runs slower at night, so everything eases down.
* An *action* (wave, hop, yawn, dance, ...) is picked at random from a pool
  that depends on mood and time of day; reactions (poke, startle, celebrate)
  interrupt it. Each action is a function of progress p in [0, 1] that returns
  pose overrides.
* Continuous layers run underneath: breathing, eye saccades or cursor tracking,
  blinks (single/double/slow), and a damped-spring antenna that lags behind
  head movement.

Robot-local coordinates: feet rest on y = 94, head top is y = -98, antenna tip
around y = -122. Positive x is the robot's left (screen right).
"""

import math
import random

from . import theme

TAU = math.tau
PI = math.pi
FEET_Y = 94


def rrect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -TAU / 4, 0)
    cr.arc(x + w - r, y + h - r, r, 0, TAU / 4)
    cr.arc(x + r, y + h - r, r, TAU / 4, TAU / 2)
    cr.arc(x + r, y + r, r, TAU / 2, 3 * TAU / 4)
    cr.close_path()


def ease(p):
    """Smoothstep 0..1."""
    p = max(0.0, min(1.0, p))
    return p * p * (3 - 2 * p)


def bump(p, a=0.0, b=1.0):
    """0 -> 1 -> 0 over [a, b], smooth."""
    if p <= a or p >= b:
        return 0.0
    return math.sin((p - a) / (b - a) * PI)


def window(p, a, b, edge=0.12):
    """~1 inside [a, b] with eased edges."""
    return ease((p - a) / edge) * ease((b - p) / edge)


# ------------------------------------------------------------------ actions
# Each returns pose overrides for progress p (0..1) and local time k (seconds).

def _wave(p, k, s=1):
    w = window(p, 0, 1, 0.15)
    if w < 0.35:
        return {"arm_r": 0.45 + w * 6, "eyes": "happy"}
    return {"arm_r": ("to", -84 + math.sin(k * 13) * 12 * w, -58 - math.cos(k * 13) * 5),
            "eyes": "happy", "head_rot": 0.06 * w}


def _hop(p, k, s=1):
    h = bump(p, 0.12, 0.88)
    squash = bump(p, 0, 0.14) + bump(p, 0.86, 1.0)
    return {"dy": -20 * h, "sy": 1 - 0.12 * squash + 0.05 * h, "sx": 1 + 0.08 * squash,
            "arm_l": 0.45 + 0.9 * h, "arm_r": 0.45 + 0.9 * h}


def _double_hop(p, k, s=1):
    return _hop((p * 2) % 1.0, k)


def _spin(p, k, s=1):
    h = bump(p, 0.05, 0.95)
    return {"turn": math.cos(ease(p) * TAU), "dy": -8 * h, "arm_l": 0.45 + h, "arm_r": 0.45 + h}


def _look_around(p, k, s=1):
    if p < 0.35:
        lx = -ease(p / 0.2)
    elif p < 0.75:
        lx = -1 + 2 * ease((p - 0.35) / 0.2)
    else:
        lx = 1 - ease((p - 0.75) / 0.2)
    return {"look": (lx * 0.9, -0.1), "head_rot": -0.09 * lx, "head_dx": 3 * lx}


def _stretch(p, k, s=1):
    w = window(p, 0, 1, 0.25)
    return {"arm_l": 0.45 + 2.35 * w, "arm_r": 0.45 + 2.35 * w, "sy": 1 + 0.07 * w,
            "eyes": "closed" if 0.2 < p < 0.8 else None, "mouth": "o" if w > 0.5 else None,
            "dy": -4 * w}


def _tap_foot(p, k, s=1):
    return {"foot_r": max(0, math.sin(k * 9)) * 5, "head_dy": abs(math.sin(k * 4.5)) * 2,
            "look": (0.4, -0.2)}


def _nod(p, k, s=1):
    return {"head_dy": math.sin(p * 2 * TAU) * 3.5 * window(p, 0, 1), "eyes": "happy"}


def _yawn(p, k, s=1):
    w = window(p, 0.1, 0.9, 0.2)
    return {"mouth": "O", "mouth_open": w, "eyes": "closed" if w > 0.3 else "half",
            "arm_l": ("to", 16, -28) if w > 0.4 else 0.45,
            "sy": 1 + 0.05 * w, "head_rot": -0.05 * w}


def _scratch(p, k, s=1):
    w = window(p, 0, 1, 0.15)
    return {"arm_r": ("to", -62, -74 + math.sin(k * 18) * 4) if w > 0.5 else 0.45,
            "head_rot": -0.08 * w, "look": (0.3, -0.8), "particle": "?" if p < 0.1 else None,
            "mouth": "flat"}


def _antenna_twirl(p, k, s=1):
    return {"antenna_spin": window(p, 0, 1, 0.2), "look": (0.0, -1.0), "eyes": "wide"}


def _peek(p, k, s=1):
    w = window(p, 0, 1, 0.25)
    return {"rot": 0.16 * w * s, "look": (s * 0.9 * w, 0), "head_dx": 4 * s * w}


def _dance(p, k, s=1):
    beat = math.sin(k * 7)
    w = window(p, 0, 1, 0.1)
    return {"rot": beat * 0.13 * w, "dy": -abs(math.cos(k * 7)) * 8 * w,
            "arm_l": 0.45 + w * (1.8 + 0.6 * beat), "arm_r": 0.45 + w * (1.8 - 0.6 * beat),
            "eyes": "happy", "mouth": "big", "particle": "note" if random.random() < 0.06 else None}


def _sigh(p, k, s=1):
    w = window(p, 0, 1, 0.3)
    return {"sy": 1 - 0.06 * w, "head_dy": 5 * w, "eyes": "half",
            "particle": "puff" if 0.45 < p < 0.5 else None}


def _shake_head(p, k, s=1):
    return {"head_rot": math.sin(p * 3 * TAU) * 0.13 * window(p, 0, 1), "eyes": "closed"}


def _cough_fit(p, k, s=1):
    jolt = max(0, math.sin(k * 16)) ** 4 * window(p, 0, 1)
    return {"dy": 3 * jolt, "head_rot": 0.09 * jolt, "sx": 1 + 0.04 * jolt,
            "eyes": "squint" if jolt > 0.3 else None,
            "arm_l": ("to", 26, -26), "particle": "puff" if jolt > 0.95 else None}


def _sneeze(p, k, s=1):
    if p < 0.6:
        b = ease(p / 0.6)
        return {"head_rot": -0.12 * b, "dy": -3 * b, "eyes": "squint", "mouth": "o"}
    s = 1 - ease((p - 0.6) / 0.4)
    return {"head_rot": 0.16 * s, "dy": 2 * s, "eyes": "closed",
            "particle": "burst" if p < 0.65 else None}


def _doze(p, k, s=1):
    sink = ease(p / 0.8) if p < 0.85 else 1 - ease((p - 0.85) / 0.06)
    awake = p > 0.86
    return {"head_dy": 6 * sink, "head_rot": 0.08 * sink, "eyes": "wide" if awake else "closed",
            "particle": "z" if not awake and random.random() < 0.02 else None,
            "dy": -6 * bump(p, 0.86, 0.96)}


def _check_sensor(p, k, s=1):
    w = window(p, 0, 1, 0.2)
    return {"look": (0, 1.0), "head_rot": 0.0, "head_dy": 3 * w,
            "arm_l": ("to", -12, 42) if w > 0.5 else 0.45, "chest_flash": w}


# reactions
def _giggle(p, k, s=1):
    s = (1 - p)
    return {"sy": 1 + math.sin(k * 30) * 0.05 * s, "sx": 1 - math.sin(k * 30) * 0.03 * s,
            "eyes": "happy", "mouth": "big", "blush": 1.0}


def _wobble(p, k, s=1):
    return {"rot": math.sin(p * 22) * 0.24 * (1 - p), "eyes": "wide"}


def _surprised(p, k, s=1):
    h = bump(p, 0.0, 0.6)
    return {"dy": -22 * h, "eyes": "wide", "mouth": "o", "arm_l": 0.45 + 1.6 * h,
            "arm_r": 0.45 + 1.6 * h}


def _dizzy(p, k, s=1):
    w = window(p, 0, 1, 0.1)
    return {"rot": math.sin(k * 3) * 0.12 * w, "eyes": "spiral", "mouth": "wavy",
            "stars": w, "head_rot": math.sin(k * 3 + 1) * 0.08 * w}


def _celebrate(p, k, s=1):
    d = _dance(p, k)
    d.update({"dy": -abs(math.sin(k * 8)) * 16 * window(p, 0, 1), "particle": "confetti"})
    return d


def _wake(p, k, s=1):
    return _stretch(p, k)


ACTIONS = {  # name: (function, duration seconds)
    "wave": (_wave, 2.2), "hop": (_hop, 0.9), "double_hop": (_double_hop, 1.6),
    "spin": (_spin, 1.3), "look_around": (_look_around, 3.2), "stretch": (_stretch, 2.4),
    "tap_foot": (_tap_foot, 2.6), "nod": (_nod, 1.4), "yawn": (_yawn, 2.6),
    "scratch": (_scratch, 2.2), "antenna_twirl": (_antenna_twirl, 1.8), "peek": (_peek, 2.2),
    "dance": (_dance, 3.6), "sigh": (_sigh, 2.4), "shake_head": (_shake_head, 1.3),
    "cough_fit": (_cough_fit, 1.8), "sneeze": (_sneeze, 1.6), "doze": (_doze, 6.0),
    "check_sensor": (_check_sensor, 2.4),
    "giggle": (_giggle, 1.3), "wobble": (_wobble, 1.5), "surprised": (_surprised, 1.1),
    "dizzy": (_dizzy, 3.2), "celebrate": (_celebrate, 3.4), "wake": (_wake, 2.4),
}

# idle pools by mood level (-1 = no data). (name, weight)
POOLS = {
    0: [("wave", 3), ("hop", 2), ("double_hop", 1), ("spin", 1), ("look_around", 3),
        ("stretch", 2), ("tap_foot", 2), ("nod", 2), ("antenna_twirl", 2), ("peek", 2),
        ("dance", 2), ("check_sensor", 1), ("scratch", 1)],
    1: [("look_around", 3), ("stretch", 2), ("tap_foot", 2), ("nod", 2), ("scratch", 2),
        ("peek", 2), ("check_sensor", 2), ("hop", 1), ("antenna_twirl", 1), ("wave", 1),
        ("yawn", 1)],
    2: [("look_around", 3), ("sigh", 2), ("check_sensor", 3), ("shake_head", 1),
        ("scratch", 2), ("sneeze", 2), ("tap_foot", 1)],
    3: [("cough_fit", 3), ("sigh", 3), ("check_sensor", 2), ("shake_head", 2), ("sneeze", 2),
        ("look_around", 1)],
    4: [("cough_fit", 4), ("sigh", 2), ("shake_head", 2), ("check_sensor", 1)],
    5: [("cough_fit", 4), ("shake_head", 2), ("sigh", 1)],
    -1: [("look_around", 3), ("scratch", 3), ("antenna_twirl", 2), ("check_sensor", 2),
         ("peek", 1)],
}
NIGHT_POOL = [("yawn", 3), ("doze", 4), ("look_around", 1), ("stretch", 1), ("nod", 1)]

CONFETTI = [theme.GOOD, theme.YELLOW, theme.ORANGE, theme.CYAN, theme.PURPLE, (1, 0.5, 0.7)]


class Robot:
    def __init__(self):
        self.clock = 0.0
        self.action = None          # (name, start_clock, duration)
        self.next_action = 3.0
        self.next_blink = 2.0
        self.blinks = []            # list of (start, dur)
        self.look = [0.0, 0.0]      # smoothed eye direction
        self.saccade = (0.0, 0.0)
        self.next_saccade = 1.0
        self.ant_x, self.ant_v = 0.0, 0.0
        self.prev_head_x = 0.0
        self.particles = []         # dicts with kind, x, y, vx, vy, age, life, ...
        self.flakes = []
        self.puff_at = 3.0
        self.pokes = []
        self.bubble = None          # (text, start_clock, duration)
        self.mini_face_until = 0.0
        self.mini_next_face = 4.0
        self.pose = {}

    # ------------------------------------------------------------ control
    def do(self, name, force=True):
        if name not in ACTIONS:
            return
        if self.action and not force:
            return
        fn, dur = ACTIONS[name]
        self.action = (name, self.clock, dur, random.choice((-1, 1)))
        self.mini_face_until = self.clock + dur

    def poke(self):
        now = self.clock
        if self.action and self.action[0] == "dizzy":
            return                  # let it recover first
        self.pokes = [x for x in self.pokes if now - x < 3.0] + [now]
        if len(self.pokes) >= 4:
            self.pokes = []
            self.do("dizzy")
            self.say("Whoa... dizzy", 2.5)
        else:
            self.do(random.choice(["giggle", "giggle", "wobble", "surprised", "spin", "hop"]))
            if random.random() < 0.35:
                self.say(random.choice(["Hehe!", "That tickles!", "Hey!", "Boop!", "Hi there!"]),
                         1.8)

    def startle(self):
        self.do("surprised")

    def celebrate(self):
        self.do("celebrate")

    def say(self, text, dur=5.0):
        self.bubble = (text, self.clock, dur)

    def bubble_state(self):
        """(text, alpha) or None."""
        if not self.bubble:
            return None
        text, start, dur = self.bubble
        age = self.clock - start
        if age > dur:
            self.bubble = None
            return None
        return text, min(1.0, age / 0.25, (dur - age) / 0.4)

    # -------------------------------------------------------------- update
    def step(self, dt, st):
        speed = 0.65 if st.get("night") else 1.0
        if st.get("level", -1) >= 3:
            speed *= 0.8
        self.clock += dt * speed
        dt *= speed
        c = self.clock
        lvl = st.get("level", -1)
        offline = st.get("offline")

        # blinks: single, double or slow
        if c > self.next_blink:
            r = random.random()
            if r < 0.2:
                self.blinks = [(c, 0.12), (c + 0.25, 0.12)]
            elif r < 0.3 or st.get("night"):
                self.blinks = [(c, 0.45)]
            else:
                self.blinks = [(c, 0.13)]
            self.next_blink = c + random.uniform(2.2, 6.0)

        # pick idle actions
        if self.action and c - self.action[1] > self.action[2]:
            self.action = None
            self.next_action = c + random.uniform(3.0, 9.0) * (1.6 if st.get("night") else 1)
        if (not self.action and c > self.next_action and not offline
                and not st.get("walking") and not st.get("dragging")):
            pool = NIGHT_POOL if st.get("night") and random.random() < 0.6 else \
                POOLS.get(lvl, POOLS[-1])
            names, weights = zip(*pool)
            self.do(random.choices(names, weights)[0])

        # eyes: follow cursor when near, otherwise wander
        if st.get("look") is not None:
            target = st["look"]
        else:
            if c > self.next_saccade:
                self.saccade = (random.uniform(-0.6, 0.6), random.uniform(-0.35, 0.3))
                if random.random() < 0.4:
                    self.saccade = (0.0, 0.0)
                self.next_saccade = c + random.uniform(0.8, 3.5)
            target = self.saccade
        k = 1 - math.exp(-dt * (14 if st.get("look") is not None else 9))
        self.look[0] += (target[0] - self.look[0]) * k
        self.look[1] += (target[1] - self.look[1]) * k

        self.pose = self._pose(st)

        # antenna spring: lags behind head motion
        head_x = self.pose["dx"] + self.pose["head_dx"] + (self.pose["rot"] +
                                                           self.pose["head_rot"]) * 110
        head_v = (head_x - self.prev_head_x) / max(dt, 1e-3)
        self.prev_head_x = head_x
        rest = math.sin(c * 1.7) * 4
        acc = -60 * (self.ant_x - rest) - 6 * self.ant_v - head_v * 0.9
        self.ant_v += acc * dt
        self.ant_x += self.ant_v * dt
        self.ant_x = max(-26, min(26, self.ant_x))

        # particles
        self._emit(st, dt)
        for p in self.particles:
            p["age"] += dt
            p["x"] += p.get("vx", 0) * dt
            p["y"] += p.get("vy", 0) * dt
            p["vy"] = p.get("vy", 0) + p.get("g", 0) * dt
            p["rot"] = p.get("rot", 0) + p.get("vr", 0) * dt
        self.particles = [p for p in self.particles if p["age"] < p["life"]]
        temp = st.get("temperature")
        if temp is not None and temp < 2 and not st.get("mini"):
            if random.random() < min(1.0, (2 - temp) / 12) * 0.25:
                self.flakes.append([random.uniform(-95, 95), -125, random.uniform(16, 34),
                                    random.uniform(0, TAU)])
        for f in self.flakes:
            f[1] += f[2] * dt
            f[0] += math.sin(c * 1.3 + f[3]) * 8 * dt
        self.flakes = [f for f in self.flakes if f[1] < 110]

        # mini mode: show face now and then instead of the AQI number
        if st.get("mini") and c > self.mini_next_face:
            self.mini_face_until = c + random.uniform(1.4, 2.2)
            self.mini_next_face = c + random.uniform(6, 11)
            if random.random() < 0.5 and not self.action:
                self.do(random.choice(["nod", "look_around", "antenna_twirl", "hop"]))

    def _emit(self, st, dt):
        c = self.clock
        part = self.pose.get("particle")
        hx = self.pose["dx"] + self.pose["head_dx"]
        if part == "puff" or part == "burst":
            n = 5 if part == "burst" else 1
            for _ in range(n):
                self.particles.append({"kind": "puff", "x": hx + 18, "y": -30, "age": 0,
                                       "life": 1.8, "vx": random.uniform(18, 40),
                                       "vy": random.uniform(-40, -20), "r": random.uniform(5, 8)})
        elif part == "note":
            self.particles.append({"kind": "note", "x": random.uniform(-70, 70), "y": -90,
                                   "age": 0, "life": 1.6, "vx": random.uniform(-10, 10),
                                   "vy": -35, "col": random.choice(CONFETTI)})
        elif part == "confetti" and random.random() < 0.7:
            for _ in range(2):
                self.particles.append({"kind": "confetti", "x": random.uniform(-90, 90),
                                       "y": -140, "age": 0, "life": 2.4,
                                       "vx": random.uniform(-20, 20), "vy": random.uniform(10, 40),
                                       "g": 40, "rot": random.uniform(0, TAU),
                                       "vr": random.uniform(-8, 8), "col": random.choice(CONFETTI)})
        elif part == "?":
            if not any(p["kind"] == "?" for p in self.particles):
                self.particles.append({"kind": "?", "x": hx + 52, "y": -110, "age": 0,
                                       "life": 1.6, "vy": -12})
        elif part == "z":
            self.particles.append({"kind": "z", "x": hx + 40, "y": -100, "age": 0, "life": 2.0,
                                   "vx": 12, "vy": -22})
        # ambient coughs when the air is bad
        lvl = st.get("level", -1)
        if lvl >= 3 and c > self.puff_at and not st.get("offline"):
            self.particles.append({"kind": "puff", "x": hx + 18, "y": -30, "age": 0, "life": 2.0,
                                   "vx": 25, "vy": -35, "r": 6})
            self.puff_at = c + random.uniform(1.2, 2.8) / (lvl - 1)

    # ---------------------------------------------------------------- pose
    def _pose(self, st):
        c = self.clock
        lvl = st.get("level", -1)
        offline = st.get("offline")
        pose = {"dx": 0.0, "dy": 0.0, "rot": 0.0, "sx": 1.0, "sy": 1.0, "turn": 1.0,
                "head_rot": 0.0, "head_dx": 0.0, "head_dy": 0.0, "arm_l": None, "arm_r": None,
                "eyes": None, "mouth": None, "mouth_open": 0.0, "blush": 0.0, "foot_l": 0.0,
                "foot_r": 0.0, "antenna_spin": 0.0, "stars": 0.0, "particle": None,
                "chest_flash": 0.0, "look": None}
        if offline:
            pose["dy"] = 2
            pose["head_dy"] = 3 + math.sin(c * 0.8) * 1.5
            pose["head_rot"] = 0.06
            return pose

        # breathing + idle bob
        bob_speed = 2.2 if lvl < 3 else 1.3
        pose["dy"] = math.sin(c * bob_speed) * 3.5
        pose["sy"] = 1 + math.sin(c * bob_speed * 0.5) * 0.012

        temp = st.get("temperature")
        if temp is not None and temp < 0:
            pose["dx"] += math.sin(c * 55) * min(1.6, -temp / 8)

        walk = st.get("walking", 0)
        if walk:
            ph = c * 11
            pose["foot_l"] = max(0, math.sin(ph)) * 7
            pose["foot_r"] = max(0, -math.sin(ph)) * 7
            pose["dy"] = -abs(math.sin(ph)) * 4
            pose["rot"] = -0.07 * walk
            pose["arm_l"] = 0.45 + math.sin(ph) * 0.45
            pose["arm_r"] = 0.45 - math.sin(ph) * 0.45
            pose["look"] = (walk * 0.8, 0)

        if self.action:
            name, start, dur, side = self.action
            out = ACTIONS[name][0]((c - start) / dur, c - start, side)
            for key, v in out.items():
                if v is None:
                    continue
                if key in ("dy", "dx", "rot", "head_rot", "head_dx", "head_dy"):
                    pose[key] += v
                elif key in ("sx", "sy"):
                    pose[key] *= v
                else:
                    pose[key] = v

        # cursor tracking overrides action look a bit, and leans the head
        lk = self.look
        if st.get("look") is not None:
            pose["head_rot"] += -lk[0] * 0.09
            pose["head_dx"] += lk[0] * 3
            pose["head_dy"] += lk[1] * 2
        elif pose["look"] is not None:
            lk = pose["look"]
        pose["look_xy"] = lk
        return pose

    # ---------------------------------------------------------------- draw
    def draw(self, cr, cx, cy, s, st):
        """Draw robot with its feet-center origin offset so (cx, cy) is its middle."""
        if st.get("mini"):
            return self._draw_mini(cr, cx, cy, s, st)
        P = self.pose or self._pose(st)
        cr.save()
        cr.translate(cx, cy)
        cr.scale(s, s)

        if st.get("night"):
            self._night_sky(cr)
        for x, y, _, _ in self.flakes:
            cr.set_source_rgba(0.85, 0.92, 1.0, 0.75)
            self._flake(cr, x, y, 3.2)

        # shadow shrinks when hopping
        lift = max(0.0, -P["dy"])
        cr.save()
        cr.translate(P["dx"], FEET_Y + 2)
        cr.scale(1, 0.22)
        cr.arc(0, 0, max(20, 58 - lift * 1.2), 0, TAU)
        cr.restore()
        cr.set_source_rgba(0, 0, 0, max(0.08, 0.28 - lift * 0.006))
        cr.fill()

        # whole-body transform: pivot at feet
        cr.translate(P["dx"], FEET_Y + P["dy"])
        cr.rotate(P["rot"])
        cr.scale(P["sx"] * P["turn"], P["sy"])
        cr.translate(0, -FEET_Y)

        self._sound_waves(cr, st)
        front = []
        for side, key in ((-1, "arm_r"), (1, "arm_l")):
            arm = P[key]
            if self._arm_in_front(arm):
                front.append((side, arm))
            else:
                self._arm(cr, side, arm, st)
        self._body(cr, st, P)
        cr.save()
        cr.translate(P["head_dx"], P["head_dy"])
        cr.translate(0, -2)
        cr.rotate(P["head_rot"])
        cr.translate(0, 2)
        self._head(cr, st, P, show_face=abs(P["turn"]) > 0.25)
        cr.restore()
        for side, arm in front:
            self._arm(cr, side, arm, st)
        cr.restore()

        # particles in un-rotated robot space
        cr.save()
        cr.translate(cx, cy)
        cr.scale(s, s)
        self._particles(cr)
        if P["stars"] > 0:
            self._dizzy_stars(cr, P)
        if st.get("alarm") and int(self.clock * 3) % 2 == 0:
            cr.set_source_rgba(*theme.RED, 0.95)
            cr.arc(-64, -112, 15, 0, TAU)
            cr.fill()
            cr.set_source_rgb(1, 1, 1)
            cr.set_line_width(4)
            cr.set_line_cap(1)
            cr.move_to(-64, -120); cr.line_to(-64, -110); cr.stroke()
            cr.arc(-64, -104, 2.2, 0, TAU); cr.fill()
        if st.get("offline"):
            for i in range(3):
                ph = (self.clock * 0.5 + i / 3) % 1
                self._zed(cr, 48 + ph * 22, -100 - ph * 40, 12 + ph * 10, 1 - ph)
        cr.restore()

    def _arm_in_front(self, arm):
        return isinstance(arm, tuple) or (arm is not None and arm > 1.6)

    def _draw_mini(self, cr, cx, cy, s, st):
        P = self.pose or self._pose(st)
        cr.save()
        cr.translate(cx, cy)
        cr.scale(s, s)
        cr.translate(P["dx"] * 0.5, P["dy"] * 0.6 + 50)
        cr.rotate(P["rot"] * 0.6 + P["head_rot"])
        cr.scale(P["sx"] * P["turn"], P["sy"])
        cr.translate(0, -50)
        show_face = self.clock < self.mini_face_until or st.get("look") is not None \
            or st.get("offline") or st.get("alarm")
        self._head(cr, st, P, show_face=show_face and abs(P["turn"]) > 0.25,
                   number=not show_face)
        cr.restore()
        cr.save()
        cr.translate(cx, cy)
        cr.scale(s, s)
        self._particles(cr)
        if P["stars"] > 0:
            self._dizzy_stars(cr, P)
        cr.restore()

    # ------------------------------------------------------------ pieces
    def _night_sky(self, cr):
        cr.set_source_rgba(0.95, 0.92, 0.7, 0.85)   # crescent moon
        cr.arc(-78, -112, 10, 0, TAU)
        cr.fill()
        cr.set_source_rgb(*theme.PAL["card_night"])   # bite out of the moon
        cr.arc(-73, -116, 9, 0, TAU)
        cr.fill()
        for i, (x, y) in enumerate(((-55, -128), (70, -118), (82, -88), (-88, -80))):
            a = 0.35 + 0.35 * math.sin(self.clock * 2 + i * 1.7)
            cr.set_source_rgba(1, 1, 0.9, a)
            cr.arc(x, y, 1.6, 0, TAU)
            cr.fill()

    def _flake(self, cr, x, y, r):
        cr.set_line_width(1.2)
        for i in range(3):
            a = i * TAU / 6
            cr.move_to(x - math.cos(a) * r, y - math.sin(a) * r)
            cr.line_to(x + math.cos(a) * r, y + math.sin(a) * r)
        cr.stroke()

    def _zed(self, cr, x, y, size, alpha):
        cr.set_source_rgba(0.8, 0.85, 0.95, max(0, alpha))
        cr.set_line_width(max(1.2, size / 7))
        cr.set_line_join(1)
        w = size * 0.6
        cr.move_to(x, y - w)
        cr.line_to(x + w, y - w)
        cr.line_to(x, y)
        cr.line_to(x + w, y)
        cr.stroke()

    def _particles(self, cr):
        for p in self.particles:
            a = 1 - p["age"] / p["life"]
            k = p["kind"]
            if k == "puff":
                g = 0.6 + p["age"] * 0.5
                cr.set_source_rgba(0.62, 0.62, 0.64, max(0, 0.55 * a))
                for dx, dy, r in ((0, 0, 1.0), (6, -3, 0.85), (-5, -4, 0.7)):
                    cr.arc(p["x"] + dx, p["y"] + dy, p["r"] * r * g, 0, TAU)
                    cr.fill()
            elif k == "note":
                cr.set_source_rgba(*p["col"], a)
                cr.arc(p["x"], p["y"], 4, 0, TAU)
                cr.fill()
                cr.set_line_width(1.8)
                cr.move_to(p["x"] + 3.6, p["y"])
                cr.line_to(p["x"] + 3.6, p["y"] - 14)
                cr.line_to(p["x"] + 9, p["y"] - 10)
                cr.stroke()
            elif k == "confetti":
                cr.save()
                cr.translate(p["x"], p["y"])
                cr.rotate(p["rot"])
                cr.scale(math.cos(p["rot"] * 2), 1)
                cr.set_source_rgba(*p["col"], a)
                cr.rectangle(-3, -1.8, 6, 3.6)
                cr.fill()
                cr.restore()
            elif k == "?":
                cr.set_source_rgba(1, 1, 1, a)
                cr.select_font_face("Sans", 0, 1)
                cr.set_font_size(22)
                cr.move_to(p["x"], p["y"])
                cr.show_text("?")
            elif k == "z":
                self._zed(cr, p["x"], p["y"], 12 + p["age"] * 5, a)

    def _dizzy_stars(self, cr, P):
        for i in range(3):
            ang = self.clock * 4 + i * TAU / 3
            x = P["dx"] + math.cos(ang) * 55
            y = -112 + math.sin(ang) * 10
            cr.set_source_rgba(1, 0.9, 0.3, P["stars"])
            self._star(cr, x, y, 6)

    def _star(self, cr, x, y, r):
        cr.new_path()
        for i in range(10):
            rr = r if i % 2 == 0 else r * 0.45
            a = -PI / 2 + i * PI / 5
            cr.line_to(x + math.cos(a) * rr, y + math.sin(a) * rr)
        cr.close_path()
        cr.fill()

    def _sound_waves(self, cr, st):
        noise = st.get("noise")
        if noise is None or noise < 60 or st.get("offline"):
            return
        n = min(3, 1 + int((noise - 60) / 7))
        ncol = theme.color_for("noise", noise)
        cr.set_line_width(3)
        for side in (-1, 1):
            for i in range(n):
                ph = (self.clock * 1.6 + i * 0.33) % 1.0
                cr.set_source_rgba(*ncol, 0.75 * (1 - ph))
                r = 16 + ph * 26
                a0 = -0.45 if side > 0 else PI - 0.45
                cr.arc(side * 74, -40, r, a0, a0 + 0.9)
                cr.stroke()

    def _metal(self, cr, y0, y1, st):
        import cairo
        g = cairo.LinearGradient(0, y0, 0, y1)
        top, bot = theme.PAL["body"], theme.PAL["body_dark"]
        temp = st.get("temperature")
        tint = (0.70, 0.85, 1.0) if temp is not None and temp < 0 else \
            (1.0, 0.65, 0.45) if temp is not None and temp > 30 else None
        if tint:
            top, bot = theme.lerp(top, tint, 0.35), theme.lerp(bot, tint, 0.25)
        if st.get("night"):
            top, bot = theme.lerp(top, (0.35, 0.4, 0.6), 0.3), theme.lerp(bot, (0.2, 0.25, 0.4), 0.3)
        g.add_color_stop_rgb(0, *top)
        g.add_color_stop_rgb(1, *bot)
        cr.set_source(g)

    def _base_arm(self, side, st):
        lvl = st.get("level", -1)
        if st.get("offline"):
            return 0.15
        if lvl >= 4 and side == 1:
            return ("to", 26, -26)   # hand over mouth
        if lvl >= 3:
            return 0.08
        return 0.45 + math.sin(self.clock * 2.2 + side) * 0.08

    def _arm(self, cr, side, arm, st):
        if arm is None:
            arm = self._base_arm(side, st)
        sx, sy = side * 42, 22
        if isinstance(arm, tuple):      # ("to", x, y): reach for a point
            ex, ey = arm[1], arm[2]
        else:                           # angle from straight down, outward positive
            ex = sx + side * math.sin(arm) * 34
            ey = sy + math.cos(arm) * 34
        cr.set_line_cap(1)
        cr.set_source_rgb(*theme.PAL["trim"])
        cr.set_line_width(9)
        mx, my = (sx + ex) / 2 + side * 4, (sy + ey) / 2
        cr.move_to(sx, sy)
        cr.curve_to(mx, my, mx, my, ex, ey)
        cr.stroke()
        cr.set_source_rgb(*theme.PAL["hand"])
        cr.arc(ex, ey, 7, 0, TAU)
        cr.fill()

    def _body(self, cr, st, P):
        col = st["color"]
        cr.set_source_rgb(*theme.PAL["trim"])
        cr.rectangle(-9, 2, 18, 12)
        cr.fill()
        # feet (can lift independently)
        for side, key in ((-1, "foot_r"), (1, "foot_l")):
            rrect(cr, side * 26 - 13, 82 - P[key], 26, 12, 6)
            cr.set_source_rgb(*theme.PAL["foot"])
            cr.fill()
        rrect(cr, -44, 10, 88, 74, 18)
        self._metal(cr, 10, 84, st)
        cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, 0.25)
        cr.set_line_width(1.5)
        cr.stroke()
        rrect(cr, -30, 24, 60, 36, 7)
        cr.set_source_rgb(*theme.PAL["screen"])
        cr.fill()
        noise = st.get("noise")
        amp = 0.15 if noise is None or st.get("offline") else min(1.0, max(0.1, (noise - 30) / 50))
        ncol = theme.color_for("noise", noise) if noise is not None else theme.GREY
        if P["chest_flash"] > 0.5:
            ncol, amp = col, 1.0
        c = self.clock
        for i in range(7):
            h = 4 + 26 * amp * (0.55 + 0.45 * math.sin(c * (5 + i * 1.7) + i * 1.3))
            cr.set_source_rgba(*ncol, 0.9)
            rrect(cr, -26 + i * 7.6, 57 - h, 5, h, 1.5)
            cr.fill()
        pulse = 0.5 + 0.5 * math.sin(c * 3)
        cr.set_source_rgba(*col, 0.6 + 0.4 * pulse)
        cr.arc(0, 72, 4.5, 0, TAU)
        cr.fill()

    def _antenna(self, cr, st, P):
        import cairo
        c = self.clock
        spin = P["antenna_spin"]
        tipx = self.ant_x + math.cos(c * 10) * 9 * spin
        tipy = -118 + math.sin(c * 10) * 4 * spin
        if st.get("look") is not None:
            tipy -= 3                     # perk up when someone's near
        cr.set_source_rgb(*theme.PAL["trim"])
        cr.set_line_width(3)
        cr.move_to(0, -96)
        cr.curve_to(0, -106, tipx * 0.6, -110, tipx, tipy)
        cr.stroke()
        bx, by = tipx, tipy - 4
        col = st["color"]
        if st.get("fetching"):
            glow, pulse = (1, 1, 1), 0.5 + 0.5 * math.sin(c * 14)
        elif st.get("alarm"):
            glow, pulse = theme.RED, 0.5 + 0.5 * math.sin(c * 10)
        elif st.get("offline"):
            glow, pulse = theme.GREY, 0.2
        else:
            glow, pulse = col, 0.5 + 0.5 * math.sin(c * 2.5)
        g = cairo.RadialGradient(bx, by, 0, bx, by, 18)
        g.add_color_stop_rgba(0, *glow, 0.55 * pulse)
        g.add_color_stop_rgba(1, *glow, 0)
        cr.set_source(g)
        cr.arc(bx, by, 18, 0, TAU)
        cr.fill()
        cr.set_source_rgb(*glow)
        cr.arc(bx, by, 6, 0, TAU)
        cr.fill()

    def _head(self, cr, st, P, show_face=True, number=False):
        import cairo
        lvl = st.get("level", -1)
        offline = st.get("offline")
        self._antenna(cr, st, P)
        for side in (-1, 1):
            rrect(cr, side * 72 - 7, -62, 14, 30, 5)
            cr.set_source_rgb(*theme.PAL["trim"])
            cr.fill()
        rrect(cr, -68, -98, 136, 96, 26)
        self._metal(cr, -98, -2, st)
        cr.fill_preserve()
        cr.set_source_rgba(0, 0, 0, 0.25)
        cr.set_line_width(1.5)
        cr.stroke()
        temp = st.get("temperature")
        if temp is not None and temp < 0:
            cr.set_source_rgba(0.95, 0.98, 1.0, 0.9)
            cr.move_to(-50, -97)
            for i in range(11):
                cr.line_to(-50 + i * 10, -97 + (5 if i % 2 else 1))
            cr.line_to(50, -97)
            cr.close_path()
            cr.fill()

        rrect(cr, -56, -86, 112, 72, 16)
        flash = lvl >= 5 and int(self.clock * 2) % 2 == 0 and not offline
        cr.set_source_rgb(0.25, 0.05, 0.08) if flash else cr.set_source_rgb(*theme.PAL["screen"])
        cr.fill_preserve()
        g = cairo.LinearGradient(0, -86, 0, -14)
        g.add_color_stop_rgba(0, 1, 1, 1, 0.07)
        g.add_color_stop_rgba(0.5, 1, 1, 1, 0.0)
        cr.set_source(g)
        cr.fill()

        face = theme.GREY if offline else (theme.PAL["face"] or st["color"])
        if st.get("night") and not offline:
            face = theme.lerp(face, (0.5, 0.55, 0.75), 0.3)
        if number:
            n = st.get("aqi")
            txt = "--" if n is None else str(n)
            cr.select_font_face("Sans", 0, 1)
            cr.set_font_size(44 if len(txt) <= 2 else 36)
            ext = cr.text_extents(txt)
            cr.set_source_rgb(*face)
            cr.move_to(-ext.x_advance / 2, -50 + ext.height / 2)
            cr.show_text(txt)
        elif show_face:
            cr.set_source_rgb(*face)
            cr.set_line_width(4.5)
            cr.set_line_cap(1)
            self._face(cr, st, P, face)

        if temp is not None and temp > 29 and not offline:
            ph = (self.clock * 0.45) % 1
            cr.set_source_rgba(0.45, 0.75, 1.0, 1 - ph * 0.6)
            x, y = 60, -80 + ph * 40
            cr.move_to(x, y - 9)
            cr.curve_to(x + 6, y - 1, x + 6, y + 5, x, y + 5)
            cr.curve_to(x - 6, y + 5, x - 6, y - 1, x, y - 9)
            cr.fill()

    def _blinking(self):
        return any(s <= self.clock < s + d for s, d in self.blinks)

    def _face(self, cr, st, P, face):
        lvl = st.get("level", -1)
        ey, exs = -56, (-24, 24)
        lx, ly = P.get("look_xy", (0, 0))
        ox, oy = lx * 7, ly * 5

        if st.get("offline"):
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
                cr.set_source_rgba(*face, 0.4 + 0.6 * abs(math.sin(self.clock * 4 + i)))
                cr.arc(-16 + i * 16, -50, 5, 0, TAU)
                cr.fill()
            return

        eyes = P["eyes"]
        if eyes is None:
            eyes = {0: "happy", 4: "squint", 5: "x"}.get(lvl, "round")
            if st.get("night") and eyes in ("round", "happy"):
                eyes = "half"
            if st.get("look") is not None and eyes == "happy":
                eyes = "round"    # make eye contact
        if self._blinking() and eyes in ("round", "wide", "half"):
            eyes = "closed"

        if eyes == "happy":
            for ex in exs:
                cr.arc(ex + ox * 0.4, ey + 6, 11, PI + 0.3, TAU - 0.3)
                cr.stroke()
        elif eyes == "x":
            for ex in exs:
                cr.move_to(ex - 8, ey - 8); cr.line_to(ex + 8, ey + 8)
                cr.move_to(ex + 8, ey - 8); cr.line_to(ex - 8, ey + 8)
            cr.stroke()
        elif eyes == "squint":
            for ex, d in ((exs[0], 1), (exs[1], -1)):
                cr.move_to(ex - 8 * d, ey - 8)
                cr.line_to(ex + 8 * d, ey)
                cr.line_to(ex - 8 * d, ey + 8)
            cr.stroke()
        elif eyes == "closed":
            for ex in exs:
                cr.move_to(ex - 9, ey + 1)
                cr.curve_to(ex - 4, ey + 5, ex + 4, ey + 5, ex + 9, ey + 1)
            cr.stroke()
        elif eyes == "spiral":
            cr.set_line_width(2.5)
            for ex in exs:
                cr.new_path()
                for i in range(40):
                    a = i * 0.45 + self.clock * 6
                    r = i * 0.28
                    cr.line_to(ex + math.cos(a) * r, ey + math.sin(a) * r)
                cr.stroke()
            cr.set_line_width(4.5)
        else:  # round / wide / half
            r = 11.5 if eyes == "wide" else 9
            for ex in exs:
                cr.set_source_rgb(*face)
                cr.arc(ex + ox, ey + oy, r, 0, TAU)
                cr.fill()
                cr.set_source_rgba(1, 1, 1, 0.85)
                cr.arc(ex + ox + 3, ey + oy - 3, 2.6, 0, TAU)
                cr.fill()
                if eyes == "half":     # sleepy lid
                    cr.set_source_rgb(*theme.PAL["screen"])
                    cr.rectangle(ex + ox - r - 1, ey + oy - r - 1, 2 * r + 2, r + 1)
                    cr.fill()
                    cr.set_source_rgb(*face)
                    cr.set_line_width(2.5)
                    cr.move_to(ex + ox - r, ey + oy)
                    cr.line_to(ex + ox + r, ey + oy)
                    cr.stroke()
                    cr.set_line_width(4.5)
            cr.set_source_rgb(*face)
            if lvl >= 2 and P["eyes"] is None:
                tilt = 4 if lvl == 2 else 8
                cr.set_line_width(3.5)
                cr.move_to(exs[0] - 11, ey - 16)
                cr.line_to(exs[0] + 9, ey - 16 - tilt)
                cr.move_to(exs[1] + 11, ey - 16)
                cr.line_to(exs[1] - 9, ey - 16 - tilt)
                cr.stroke()
                cr.set_line_width(4.5)

        blush = P["blush"] or (1.0 if lvl == 0 else 0.0)
        if blush:
            cr.set_source_rgba(1.0, 0.45, 0.55, 0.45 * blush)
            for ex in exs:
                cr.arc(ex * 1.45, -38, 6, 0, TAU)
                cr.fill()
            cr.set_source_rgb(*face)

        my = -30
        mouth = P["mouth"]
        if mouth is None:
            mouth = {0: "smile", 1: "small", 2: "flat", 3: "wavy"}.get(lvl, "mask")
            if lvl < 0:
                mouth = "o"
        if mouth == "smile":
            cr.arc(0, my - 8, 16, 0.25, PI - 0.25)
            cr.stroke()
        elif mouth == "big":
            cr.move_to(-16, my - 6)
            cr.curve_to(-12, my + 10, 12, my + 10, 16, my - 6)
            cr.close_path()
            cr.fill()
        elif mouth == "small":
            cr.arc(0, my - 10, 11, 0.5, PI - 0.5)
            cr.stroke()
        elif mouth == "flat":
            cr.move_to(-11, my); cr.line_to(11, my)
            cr.stroke()
        elif mouth == "wavy":
            cr.move_to(-14, my)
            for i in range(1, 5):
                cr.line_to(-14 + i * 7, my + (-4 if i % 2 else 3))
            cr.stroke()
        elif mouth == "o":
            cr.arc(0, my - 3, 4.5, 0, TAU)
            cr.stroke()
        elif mouth == "O":
            o = max(0.2, P["mouth_open"])
            cr.save()
            cr.translate(0, my - 4)
            cr.scale(1, 0.6 + o * 0.8)
            cr.arc(0, 0, 9, 0, TAU)
            cr.restore()
            cr.fill()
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
