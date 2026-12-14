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
