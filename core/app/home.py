"""The owner's home on the network map: a house, an apartment building or an office, drawn where the router is.

detect  -> guesses the city from this server's public internet address (ipwho.is). Nothing is saved.
lookup  -> the owner may type their address to get the real building's outline and floor count from OpenStreetMap
           (Nominatim + Overpass). Only the outline (in metres around its own centre, no coordinates) and the floor
           count are returned; the address itself is never saved or logged.
save    -> stores the owner's choice in /data/config.json: type, label (e.g. the city), floors, the owner's floor, outline.
"""
import json, math, urllib.parse, urllib.request

import brain

TYPES = {"house": "House", "apartment": "Apartment building", "office": "Office", "cabin": "Cabin / small house"}
UA = {"User-Agent": "BuildYourOwnJarvis/2.0 (self-hosted assistant; github.com/Arke1d1an/build-your-own-jarvis)"}
OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter")
DEFAULT = {"type": "house", "label": "", "levels": 2, "floor": 1, "footprint": None}


def _get(url, data=None, timeout=20):
    req = urllib.request.Request(url, data=data, headers=dict(UA, **({"Content-Type": "application/x-www-form-urlencoded"} if data else {})))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def public():
    h = dict(DEFAULT)
    h.update(brain.config().get("home") or {})
    return h


def detect():
    j = _get("https://ipwho.is/?fields=success,city,region,country,country_code")
    if not j.get("success"):
        return {"ok": False, "message": "Couldn't guess the city from this connection."}
    label = ", ".join(x for x in (j.get("city"), j.get("country_code") or j.get("country")) if x)
    return {"ok": True, "message": "Looks like %s." % (label or "an unknown place"), "label": label,
            "city": j.get("city"), "region": j.get("region"), "country": j.get("country")}


def _local(geom, lat0, lon0):
    k = math.cos(math.radians(lat0))
    return [[round((p["lon"] - lon0) * 111320 * k, 1), round((p["lat"] - lat0) * 110540, 1)] for p in geom]


def _inside(pt, poly):
    x, y, c = pt[0], pt[1], False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / ((y2 - y1) or 1e-9) + x1:
            c = not c
    return c


def _simplify(pts, n=60):
    if len(pts) <= n:
        return pts
    step = len(pts) / n
    return [pts[int(i * step)] for i in range(n)]


def lookup(address):
    address = str(address or "").strip()[:200]
    if len(address) < 5:
        return {"ok": False, "message": "Type a street address."}
    found = _get("https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({"q": address, "format": "jsonv2", "limit": 1}))
    if not found:
        return {"ok": False, "message": "OpenStreetMap doesn't know that address. Pick a home type instead."}
    lat, lon = float(found[0]["lat"]), float(found[0]["lon"])
    q = '[out:json][timeout:20];(way(around:30,%f,%f)["building"];);out geom tags;' % (lat, lon)
    res, err = None, None
    for mirror in OVERPASS:                                 # public Overpass servers are often busy: try the next one
        try:
            res = _get(mirror, urllib.parse.urlencode({"data": q}).encode(), timeout=30); break
        except Exception as e:
            err = e
    if res is None:
        return {"ok": False, "message": "OpenStreetMap's building servers are busy or down right now. Try again later, or pick a "
                                        "home type (your address was not kept)."}
    best, best_d = None, 1e9
    for el in res.get("elements", []):
        g = el.get("geometry") or []
        if len(g) < 4:
            continue
        poly = _local(g, lat, lon)
        cx, cy = sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)
        d = 0 if _inside((0, 0), poly) else math.hypot(cx, cy)
        if d < best_d:
            best, best_d = (el, poly), d
    if not best:
        return {"ok": False, "message": "No building outline there on OpenStreetMap. Pick a home type instead."}
    el, poly = best
    cx, cy = sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly)
    poly = _simplify([[round(p[0] - cx, 1), round(p[1] - cy, 1)] for p in poly[:-1]])
    tags = el.get("tags") or {}
    b = tags.get("building", "yes")
    typ = ("apartment" if b in ("apartments", "residential", "dormitory") else "office" if b in ("commercial", "office", "retail", "industrial")
           else "cabin" if b in ("cabin", "hut", "bungalow") else "house")
    try:
        levels = max(1, min(80, int(float(tags.get("building:levels", "")))))
    except ValueError:
        levels = {"apartment": 4, "office": 3}.get(typ, 2)
    size = max(max(abs(p[0]) for p in poly), max(abs(p[1]) for p in poly)) * 2
    return {"ok": True, "message": "Found a %s outline, about %d m across, %d floor%s." % (TYPES[typ].lower(), size, levels, "s" if levels > 1 else ""),
            "type": typ, "levels": levels, "footprint": poly, "levels_known": "building:levels" in tags}


def save(body):
    h = public()
    t = str(body.get("type") or h["type"])
    if t not in TYPES:
        return {"ok": False, "message": "Unknown home type."}
    h["type"] = t
    h["label"] = str(body.get("label", h.get("label") or "")).strip()[:40]
    try:
        h["levels"] = max(1, min(80, int(body.get("levels", h["levels"]))))
        h["floor"] = max(1, min(h["levels"], int(body.get("floor", h.get("floor") or 1))))
    except (TypeError, ValueError):
        return {"ok": False, "message": "Floors must be numbers."}
    fp = body.get("footprint", h.get("footprint"))
    if fp:
        try:
            fp = [[max(-400.0, min(400.0, float(p[0]))), max(-400.0, min(400.0, float(p[1])))] for p in fp][:80]
            fp = fp if len(fp) >= 3 else None
        except (TypeError, ValueError, IndexError):
            fp = None
    h["footprint"] = fp or None
    brain.update_config({"home": h})
    return {"ok": True, "message": "Home saved: %s%s." % (TYPES[t], (" in " + h["label"]) if h["label"] else ""), "home": h}


def handle(body):
    a = str(body.get("action") or "")
    if a == "detect":
        return detect()
    if a == "lookup":
        return lookup(body.get("address"))
    if a == "save":
        return save(body)
    if a == "clear_outline":
        h = public(); h["footprint"] = None; brain.update_config({"home": h})
        return {"ok": True, "message": "Outline removed.", "home": h}
    return {"ok": False, "message": "Unknown action."}
