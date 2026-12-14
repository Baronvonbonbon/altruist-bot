"""Data sources and lookups.

* LocalSource            - an Altruist (or other airrohr-style) device on your LAN
* PublicSource           - a Robonomics map sensor via the RoSeMAN API
* SensorCommunitySource  - a Sensor.Community station via data.sensor.community

Also: US EPA AQI math, LAN discovery, geocoding and nearest-sensor search.
"""

import calendar
import concurrent.futures
import html
import ipaddress
import json
import math
import re
import socket
import time
import urllib.parse
import urllib.request

from . import HOMEPAGE, __version__

ROSEMAN = "https://roseman.robonomics.network/api/v2/sensor"
SC_API = "https://data.sensor.community/airrohr/v1"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
# Identifies the app to public APIs (Nominatim's usage policy requires it).
UA = f"altruist-bot/{__version__} (+{HOMEPAGE})" if HOMEPAGE else \
    f"altruist-bot/{__version__} (desktop air-quality widget)"


def _get(url, timeout=8):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def _json(url, timeout=8):
    return json.loads(_get(url, timeout))


# --------------------------------------------------------------------- AQI
# US EPA breakpoints (PM2.5 per the 2024 revision).
_PM25 = [(0.0, 9.0, 0, 50), (9.1, 35.4, 51, 100), (35.5, 55.4, 101, 150),
         (55.5, 125.4, 151, 200), (125.5, 225.4, 201, 300), (225.5, 325.4, 301, 500)]
_PM10 = [(0, 54, 0, 50), (55, 154, 51, 100), (155, 254, 101, 150),
         (255, 354, 151, 200), (355, 424, 201, 300), (425, 604, 301, 500)]

AQI_LEVELS = [  # (max aqi, label, rgb)
    (50, "Good", (0.30, 0.85, 0.45)),
    (100, "Moderate", (0.98, 0.85, 0.25)),
    (150, "Unhealthy for sensitive", (1.00, 0.55, 0.20)),
    (200, "Unhealthy", (0.95, 0.27, 0.27)),
    (300, "Very unhealthy", (0.66, 0.35, 0.85)),
    (10**9, "Hazardous", (0.80, 0.22, 0.50)),
]


def _sub_aqi(c, table, decimals):
    c = round(c, decimals)
    for lo, hi, alo, ahi in table:
        if c <= hi:
            return round((ahi - alo) / (hi - lo) * (max(c, lo) - lo) + alo)
    return 500


def compute_aqi(pm25=None, pm10=None):
    vals = []
    if pm25 is not None:
        vals.append(_sub_aqi(pm25, _PM25, 1))
    if pm10 is not None:
        vals.append(_sub_aqi(pm10, _PM10, 0))
    return max(vals) if vals else None


def aqi_level(aqi):
    """Return (index 0-5, label, rgb); index -1 when there is no PM data."""
    if aqi is None:
        return (-1, "No data", (0.55, 0.6, 0.68))
    for i, (mx, label, rgb) in enumerate(AQI_LEVELS):
        if aqi <= mx:
            return (i, label, rgb)


# ------------------------------------------------------------ normalizing
def norm_key(vt):
    """Map firmware / API value_type names onto the widget's unified keys."""
    k = vt.lower()
    if k == "signal":
        return "signal"
    if k in ("p2", "pm25") or k.endswith("_p2"):
        return "pm25"
    if k in ("p1", "pm10") or k.endswith("_p1"):
        return "pm10"
    if k in ("p0", "pm1") or k.endswith("_p0"):
        return "pm1"
    if k.endswith("temperature"):
        return "temperature"
    if k.endswith("humidity"):
        return "humidity"
    if k.endswith("pressure"):          # station pressure, not *_at_sealevel
        return "pressure"
    if "noisemax" in k or k.endswith("noise_la_max"):
        return "noise_max"
    if "noiseavg" in k or k.endswith("noise_laeq") or k == "noise":
        return "noise"
    if k in ("co2", "co2_ppm") or k.endswith("_co2"):
        return "co2"
    return None


def _num(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def normalize(pairs):
    """pairs: iterable of (value_type, value). Returns unified dict + aqi."""
    vals = {}
    for vt, v in pairs:
        k, f = norm_key(vt), _num(v)
        if k and f is not None:
            vals[k] = f
    if vals.get("pressure", 0) > 2000:   # Pa -> hPa
        vals["pressure"] /= 100.0
    vals["aqi"] = compute_aqi(vals.get("pm25"), vals.get("pm10"))
    return vals


# ---------------------------------------------------------------- sources
class LocalSource:
    kind = "local"
    network = "Local"

    def __init__(self, host, name=None):
        self.host = host.strip().removeprefix("http://").rstrip("/")
        self.name = name or self.host
        self._health = {}
        self._health_at = 0

    @property
    def key(self):
        return "local:" + self.host

    @property
    def page(self):
        return f"http://{self.host}/"

    def to_dict(self):
        return {"type": "local", "host": self.host, "name": self.name}

    def fetch(self):
        d = _json(f"http://{self.host}/data.json", timeout=6)
        vals = normalize((i.get("value_type", ""), i.get("value"))
                         for i in d.get("sensordatavalues", []))
        meta = {"id": d.get("sensor_id", ""), "firmware": d.get("software_version", "")}
        if time.time() - self._health_at > 120:
            try:
                self._health = parse_status(_get(f"http://{self.host}/status", timeout=6))
                self._health_at = time.time()
            except Exception:
                pass  # non-Altruist airrohr firmware has no /status table
        meta["health"] = dict(self._health)
        return vals, meta


def parse_status(page):
    rows = re.findall(r"<tr><td>(.*?)</td><td class='r'>(.*?)</td></tr>", page)
    out, section = {}, ""
    for k, v in rows:
        k = html.unescape(re.sub(r"<[^>]+>", "", k)).strip()
        v = html.unescape(re.sub(r"<[^>]+>", "", v)).replace("\xa0", " ").strip()
        if k.startswith("Robonomics"):
            section = k
            out[k] = v
        elif k in ("count success sends", "last send time") and section:
            out[f"{section} {k}"] = v
        else:
            out[k] = v
    return out


class PublicSource:
    """A sensor on the Robonomics map (sensors.social)."""
    kind = "public"
    network = "Robonomics"

    def __init__(self, sensor_id, name=None):
        self.sensor_id = sensor_id.strip()
        self.name = name or ("Robonomics " + self.sensor_id[:6])

    @property
    def key(self):
        return "public:" + self.sensor_id

    @property
    def page(self):
        return "https://sensors.social/"

    def to_dict(self):
        return {"type": "public", "id": self.sensor_id, "name": self.name}

    def fetch(self):
        now = int(time.time())
        d = _json(f"{ROSEMAN}/{self.sensor_id}/{now - 3 * 3600}/{now}", timeout=20)
        rows = sorted(d.get("result") or [], key=lambda r: r.get("timestamp", 0))
        if not rows:
            raise RuntimeError("no data from this sensor in the last 3 h")
        history = [(r["timestamp"], normalize((r.get("data") or {}).items())) for r in rows]
        for _, v in history:
            if "pressure" in v:          # Altruist publishes mmHg to the map
                v["pressure"] *= 1.333224
        vals = {}
        for _, v in history:  # some rows only carry a subset; keep latest of each
            vals.update({k: x for k, x in v.items() if x is not None})
        vals["aqi"] = compute_aqi(vals.get("pm25"), vals.get("pm10"))
        geo = rows[-1].get("geo") or {}
        meta = {"id": self.sensor_id, "geo": (geo.get("lat"), geo.get("lng")),
                "updated": rows[-1].get("timestamp"), "history": history}
        return vals, meta


class SensorCommunitySource:
    """A Sensor.Community (ex-luftdaten) station, identified by location id.

    A station usually has several sensors (e.g. SDS011 for PM, BME280 for
    weather); their latest values are merged."""
    kind = "sc"
    network = "Sensor.Community"

    def __init__(self, location_id, lat, lon, name=None):
        self.location_id = int(location_id)
        self.lat, self.lon = float(lat), float(lon)
        self.name = name or f"Station #{self.location_id}"

    @property
    def key(self):
        return f"sc:{self.location_id}"

    @property
    def page(self):
        return f"https://maps.sensor.community/#14/{self.lat:.4f}/{self.lon:.4f}"

    def to_dict(self):
        return {"type": "sc", "location": self.location_id, "lat": self.lat,
                "lon": self.lon, "name": self.name}

    def fetch(self):
        rows = []
        for radius in (1, 3):  # API truncates fractional km radii to 0
            d = _json(f"{SC_API}/filter/area={self.lat},{self.lon},{radius}", timeout=20)
            rows = [e for e in d if (e.get("location") or {}).get("id") == self.location_id]
            if rows:
                break
        if not rows:
            raise RuntimeError("station sent no data in the last 5 min")
        rows.sort(key=lambda e: e.get("timestamp", ""))
        vals = normalize((v.get("value_type", ""), v.get("value"))
                         for e in rows for v in e.get("sensordatavalues", []))
        ts = _sc_ts(rows[-1].get("timestamp"))
        meta = {"id": str(self.location_id), "geo": (self.lat, self.lon), "updated": ts,
                "sensors": sorted({e["sensor"]["sensor_type"]["name"] for e in rows})}
        return vals, meta


def _sc_ts(s):
    try:
        return calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M:%S"))  # API is UTC
    except (TypeError, ValueError):
        return None


def source_from_dict(d):
    t = d.get("type")
    if t == "public":
        return PublicSource(d["id"], d.get("name"))
    if t == "sc":
        return SensorCommunitySource(d["location"], d["lat"], d["lon"], d.get("name"))
    return LocalSource(d["host"], d.get("name"))


# ---------------------------------------------------------------- location
def haversine_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def geocode(query):
    """Place name / postcode -> list of (label, lat, lon). Uses OSM Nominatim."""
    q = urllib.parse.urlencode({"q": query, "format": "jsonv2", "limit": 5})
    return [(r["display_name"], float(r["lat"]), float(r["lon"]))
            for r in _json(f"{NOMINATIM}?{q}", timeout=15)]


# Each nearby_* returns candidate dicts:
#   {network, name, detail, lat, lon, km, ts, source}

def nearby_robonomics(lat, lon, hours=24):
    now = int(time.time())
    d = _json(f"{ROSEMAN}/markers/{now - hours * 3600}/{now}", timeout=30)
    out = []
    for m in d.get("result") or []:
        geo = m.get("geo") or {}
        la, lo = _num(geo.get("lat")), _num(geo.get("lng"))
        if la is None or lo is None or (abs(la) < 1e-6 and abs(lo) < 1e-6):
            continue  # no location set
        model = m.get("device_model") or "sensor"
        out.append({"network": "Robonomics", "name": f"{model.title()} {m['sensor_id'][:6]}",
                    "detail": model, "lat": la, "lon": lo,
                    "km": haversine_km(lat, lon, la, lo), "ts": m.get("timestamp", 0),
                    "source": PublicSource(m["sensor_id"])})
    return out


def nearby_sensor_community(lat, lon, want=15):
    """Widen the search radius until enough stations turn up."""
    for radius in (5, 25, 100, 400):
        d = _json(f"{SC_API}/filter/area={lat},{lon},{radius}", timeout=40)
        stations = {}
        for e in d:
            loc = e.get("location") or {}
            if loc.get("indoor"):
                continue
            la, lo = _num(loc.get("latitude")), _num(loc.get("longitude"))
            if la is None or lo is None:
                continue
            s = stations.setdefault(loc["id"], {"lat": la, "lon": lo, "types": set(),
                                                "country": loc.get("country", ""), "ts": 0})
            s["types"].add(e["sensor"]["sensor_type"]["name"])
            s["ts"] = max(s["ts"], _sc_ts(e.get("timestamp")) or 0)
        if len(stations) >= want or radius == 400:
            break
    out = []
    for lid, s in stations.items():
        name = f"Station #{lid}"
        out.append({"network": "Sensor.Community", "name": name,
                    "detail": ", ".join(sorted(s["types"])), "lat": s["lat"], "lon": s["lon"],
                    "km": haversine_km(lat, lon, s["lat"], s["lon"]), "ts": s["ts"],
                    "source": SensorCommunitySource(lid, s["lat"], s["lon"], name)})
    return out


def nearby_all(lat, lon, limit=60):
    """Query every public network in parallel; returns (candidates, errors)."""
    results, errors = [], []
    with concurrent.futures.ThreadPoolExecutor(2) as ex:
        futs = {ex.submit(nearby_robonomics, lat, lon): "Robonomics",
                ex.submit(nearby_sensor_community, lat, lon): "Sensor.Community"}
        for f in concurrent.futures.as_completed(futs):
            try:
                results += f.result()
            except Exception as e:
                errors.append(f"{futs[f]}: {e}")
    results.sort(key=lambda r: r["km"])
    # nearest overall, but never let a dense network crowd the others out
    keep = results[:limit]
    for net in {r["network"] for r in results}:
        keep += [r for r in results if r["network"] == net][:10]
    seen, out = set(), []
    for r in sorted(keep, key=lambda r: r["km"]):
        if r["source"].key not in seen:
            seen.add(r["source"].key)
            out.append(r)
    return out, errors


# --------------------------------------------------------------- discovery
def _local_subnet():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 80))  # no packets sent; just picks the route
        ip = s.getsockname()[0]
    finally:
        s.close()
    return ipaddress.ip_network(ip + "/24", strict=False)


def _probe(ip):
    try:
        d = _json(f"http://{ip}/data.json", timeout=1.5)
        if "sensordatavalues" in d:
            return {"host": str(ip), "id": str(d.get("sensor_id", "")),
                    "firmware": d.get("software_version", "")}
    except Exception:
        return None


def discover_lan():
    """Probe the local /24 for airrohr-style data.json endpoints (Altruist, etc.)."""
    net = _local_subnet()
    with concurrent.futures.ThreadPoolExecutor(64) as ex:
        return [r for r in ex.map(_probe, net.hosts()) if r]
