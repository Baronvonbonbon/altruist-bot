"""Color coordination for every measured value."""

from .sources import aqi_level, compute_aqi

GOOD = (0.30, 0.85, 0.45)
LIME = (0.65, 0.88, 0.30)
YELLOW = (0.98, 0.85, 0.25)
ORANGE = (1.00, 0.55, 0.20)
RED = (0.95, 0.27, 0.27)
PURPLE = (0.66, 0.35, 0.85)
COLD = (0.35, 0.55, 1.00)
CYAN = (0.30, 0.80, 0.95)
NEUTRAL = (0.72, 0.80, 0.92)
GREY = (0.55, 0.60, 0.68)


# ------------------------------------------------------------ user palettes
# Robot skins: the user picks body, trim, screen and panel (card) colors; the
# rest (shading, hands, feet, text) is derived so any combination stays coherent.
SKINS = {
    "silver": ("Classic silver", dict(body=(0.86, 0.90, 0.95), trim=(0.45, 0.50, 0.60),
                                      screen=(0.06, 0.08, 0.13), card=(0.07, 0.09, 0.13))),
    "gold": ("Gold", dict(body=(0.98, 0.84, 0.46), trim=(0.60, 0.44, 0.20),
                          screen=(0.10, 0.07, 0.04), card=(0.12, 0.09, 0.06))),
    "bubblegum": ("Bubblegum", dict(body=(1.00, 0.78, 0.87), trim=(0.80, 0.42, 0.60),
                                    screen=(0.16, 0.06, 0.12), card=(0.17, 0.08, 0.14))),
    "mint": ("Mint", dict(body=(0.76, 0.95, 0.86), trim=(0.30, 0.60, 0.52),
                          screen=(0.04, 0.12, 0.10), card=(0.05, 0.12, 0.11))),
    "ocean": ("Ocean", dict(body=(0.64, 0.81, 0.98), trim=(0.18, 0.36, 0.62),
                            screen=(0.03, 0.07, 0.15), card=(0.04, 0.08, 0.16))),
    "retro": ("Retro", dict(body=(0.95, 0.91, 0.80), trim=(0.85, 0.42, 0.18),
                            screen=(0.08, 0.12, 0.08), card=(0.13, 0.12, 0.10))),
    "midnight": ("Midnight", dict(body=(0.36, 0.38, 0.46), trim=(0.17, 0.19, 0.24),
                                  screen=(0.02, 0.02, 0.04), card=(0.03, 0.03, 0.05))),
    "paper": ("Paper (light panel)", dict(body=(0.86, 0.90, 0.95), trim=(0.45, 0.50, 0.60),
                                          screen=(0.06, 0.08, 0.13), card=(0.95, 0.96, 0.98))),
}
SKIN_KEYS = ("body", "trim", "screen", "card")

AQI_SCALES = {
    "epa": ("US EPA standard", [(0.30, 0.85, 0.45), (0.98, 0.85, 0.25), (1.00, 0.55, 0.20),
                                (0.95, 0.27, 0.27), (0.66, 0.35, 0.85), (0.80, 0.22, 0.50)]),
    "colorblind": ("Colorblind-friendly", [(0.30, 0.62, 0.98), (0.35, 0.82, 0.80),
                                           (0.97, 0.86, 0.30), (0.98, 0.55, 0.12),
                                           (0.86, 0.24, 0.45), (0.55, 0.22, 0.68)]),
    "pastel": ("Pastel", [(0.56, 0.90, 0.66), (0.99, 0.90, 0.55), (1.00, 0.72, 0.50),
                          (0.97, 0.55, 0.55), (0.80, 0.62, 0.92), (0.88, 0.52, 0.70)]),
    "neon": ("Neon", [(0.20, 1.00, 0.45), (1.00, 0.95, 0.10), (1.00, 0.50, 0.00),
                      (1.00, 0.10, 0.25), (0.75, 0.20, 1.00), (1.00, 0.10, 0.70)]),
}

PAL = {}


def luminance(c):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def apply_palette(look=None):
    """Load colors from the config's "appearance" dict (None = defaults)."""
    from . import sources
    look = look or {}
    base = SKINS.get(look.get("skin"), SKINS["silver"])[1]
    for k in SKIN_KEYS:
        v = look.get(k)
        PAL[k] = tuple(v) if v else base[k]
    body, trim, card = PAL["body"], PAL["trim"], PAL["card"]
    PAL["body_dark"] = lerp(body, trim, 0.55)
    PAL["hand"] = lerp(body, trim, 0.12)
    PAL["foot"] = lerp(trim, (0, 0, 0), 0.12)
    PAL["face"] = tuple(look["face"]) if look.get("face") else None
    light = luminance(card) > 0.5
    PAL["light"] = light
    PAL["text"] = (0.10, 0.12, 0.17) if light else (0.90, 0.93, 0.97)
    PAL["label"] = (0.30, 0.34, 0.42) if light else (0.70, 0.75, 0.82)
    PAL["card_night"] = lerp(card, (0, 0, 0), 0.08 if light else 0.3)
    scale = look.get("aqi_colors") or AQI_SCALES.get(look.get("aqi_scale"), AQI_SCALES["epa"])[1]
    for i, c in enumerate(scale[:6]):
        mx, label, _ = sources.AQI_LEVELS[i]
        sources.AQI_LEVELS[i] = (mx, label, tuple(c))


def ink(c):
    """Readable version of a data color on the current panel (darker on light panels)."""
    if not PAL.get("light"):
        return c
    lum = luminance(c)
    return lerp(c, (0, 0, 0), max(0.0, min(0.6, (lum - 0.35) * 1.2)))


def lerp(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def _ramp(v, stops):
    """stops: [(value, rgb), ...] ascending; linear blend between them."""
    if v <= stops[0][0]:
        return stops[0][1]
    for (v0, c0), (v1, c1) in zip(stops, stops[1:]):
        if v <= v1:
            return lerp(c0, c1, (v - v0) / (v1 - v0))
    return stops[-1][1]


def color_for(key, v, trend=None):
    if v is None:
        return GREY
    if key == "aqi":
        return aqi_level(v)[2]
    if key == "pm25":
        return aqi_level(compute_aqi(pm25=v))[2]
    if key == "pm10":
        return aqi_level(compute_aqi(pm10=v))[2]
    if key == "temperature":
        return _ramp(v, [(-15, (0.45, 0.40, 1.0)), (0, COLD), (10, CYAN),
                         (20, GOOD), (27, YELLOW), (32, ORANGE), (38, RED)])
    if key == "humidity":
        return _ramp(v, [(15, ORANGE), (30, YELLOW), (40, GOOD), (60, GOOD),
                         (75, CYAN), (90, COLD)])
    if key in ("noise", "noise_max"):
        return _ramp(v, [(35, GOOD), (50, LIME), (60, YELLOW), (70, ORANGE), (82, RED)])
    if key == "signal":
        return _ramp(v, [(-90, RED), (-80, ORANGE), (-70, YELLOW), (-60, GOOD)])
    if key == "co2":
        return _ramp(v, [(450, GOOD), (800, YELLOW), (1200, ORANGE), (2000, RED)])
    if key == "pressure":
        # station pressure isn't sea-level corrected, so color by 3h trend
        if trend is None:
            return NEUTRAL
        if trend < -3:
            return ORANGE   # falling fast: weather turning
        if trend < -1:
            return YELLOW
        if trend > 1:
            return CYAN
        return NEUTRAL
    return NEUTRAL


apply_palette()
