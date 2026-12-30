"""World Watch extras: weather at any point (NWS), emergency places (FEMA open shelters + OpenStreetMap
hospitals/fire/police/community centres), and the offline emergency card. Imported by worldfeed.py; every function
returns plain JSON-able data."""
import csv, io, json, math, os, struct, threading, time, urllib.parse, urllib.request, zipfile

UA = "WorldWatch/3.0 (Jarvis project; self-hosted globe)"
HERE = os.path.dirname(os.path.abspath(__file__))


def get(url, timeout=25, accept="application/json"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def jget(url, timeout=25, accept="application/json"):
    return json.loads(get(url, timeout, accept))



# ------------------------------------------------------------------ weather (NWS, any US point)
_points = {}


def get_weather(lat, lon):
    key = "%.3f,%.3f" % (lat, lon)
    pt = _points.get(key)
    if not pt or time.time() - pt[0] > 86400:
        p = jget("https://api.weather.gov/points/" + key, 20, "application/geo+json")["properties"]
        pt = (time.time(), p); _points[key] = pt
    p = pt[1]
    place = p.get("relativeLocation", {}).get("properties", {})
    out = {"place": ", ".join(x for x in (place.get("city"), place.get("state")) if x), "office": p.get("cwa")}
    try:
        out["periods"] = [{k: x.get(k) for k in ("name", "temperature", "temperatureUnit", "windSpeed", "windDirection",
                                                  "shortForecast", "detailedForecast", "isDaytime", "icon")}
                          | {"pop": (x.get("probabilityOfPrecipitation") or {}).get("value")}
                          for x in jget(p["forecast"], 20, "application/geo+json")["properties"]["periods"][:8]]
    except Exception:
        out["periods"] = []
    try:
        out["hourly"] = [{"t": x["startTime"], "temp": x["temperature"], "pop": (x.get("probabilityOfPrecipitation") or {}).get("value"),
                          "sf": x["shortForecast"], "wind": x["windSpeed"]}
                         for x in jget(p["forecastHourly"], 20, "application/geo+json")["properties"]["periods"][:24]]
    except Exception:
        out["hourly"] = []
    try:
        st = jget(p["observationStations"], 20, "application/geo+json")["features"][0]
        o = jget(st["id"] + "/observations/latest", 20, "application/geo+json")["properties"]
        c = (o.get("temperature") or {}).get("value")
        w = (o.get("windSpeed") or {}).get("value")
        out["now"] = {"station": st["properties"].get("name"), "desc": o.get("textDescription"),
                      "tempF": round(c * 9 / 5 + 32) if c is not None else None,
                      "windMph": round(w * 0.621) if w is not None else None,
                      "hum": round((o.get("relativeHumidity") or {}).get("value") or 0) or None, "time": o.get("timestamp")}
    except Exception:
        out["now"] = None
    a = jget("https://api.weather.gov/alerts/active?point=" + key, 20, "application/geo+json")
    out["alerts"] = [{k: f["properties"].get(k) for k in ("event", "severity", "urgency", "headline", "description",
                                                          "instruction", "ends", "expires", "senderName", "id")}
                     for f in a.get("features", [])]
    return out


def get_radar():
    d = jget("https://api.rainviewer.com/public/weather-maps.json", 15)
    return {"host": d["host"], "frames": [f["path"] for f in d.get("radar", {}).get("past", [])][-12:],
            "times": [f["time"] for f in d.get("radar", {}).get("past", [])][-12:]}


# ------------------------------------------------------------------ emergency places
OVERPASS = "https://overpass-api.de/api/interpreter"
KIND = [("amenity", "hospital", "hospital"), ("amenity", "fire_station", "fire"), ("amenity", "police", "police"),
        ("emergency", "assembly_point", "assembly"), ("amenity", "community_centre", "community"),
        ("social_facility", "shelter", "shelter")]


def get_places(lat, lon, km=25):
    out = []
    q = "[out:json][timeout:50];(" + "".join(
        'nwr["%s"="%s"](around:%d,%.4f,%.4f);' % (k, v, km * 1000, lat, lon) for k, v, _ in KIND) + ");out center tags;"
    req = urllib.request.Request(OVERPASS, data=urllib.parse.urlencode({"data": q}).encode(),
                                 headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        els = json.loads(r.read()).get("elements", [])
    for e in els:
        t = e.get("tags", {})
        la = e.get("lat") or (e.get("center") or {}).get("lat"); lo = e.get("lon") or (e.get("center") or {}).get("lon")
        if la is None:
            continue
        kind = next((name for k, v, name in KIND if t.get(k) == v), "other")
        if kind == "hospital" and t.get("emergency") == "no":
            kind = "clinic"
        addr = " ".join(x for x in (t.get("addr:housenumber"), t.get("addr:street")) if x)
        out.append({"k": kind, "n": t.get("name") or t.get("official_name") or kind.title(), "lat": round(la, 5), "lon": round(lo, 5),
                    "a": addr + (", " + t["addr:city"] if t.get("addr:city") else ""), "ph": t.get("phone") or t.get("contact:phone") or "",
                    "er": t.get("emergency") == "yes"})
    try:   # Red Cross / FEMA shelters that are OPEN right now (usually none unless there's a disaster)
        env = "%.3f,%.3f,%.3f,%.3f" % (lon - 1.2, lat - 0.8, lon + 1.2, lat + 0.8)
        f = jget("https://gis.fema.gov/arcgis/rest/services/NSS/OpenShelters/FeatureServer/0/query?" + urllib.parse.urlencode(
            {"where": "1=1", "geometry": env, "geometryType": "esriGeometryEnvelope", "inSR": 4326, "outSR": 4326,
             "outFields": "shelter_name,address,city,state,shelter_status,evacuation_capacity,org_name,pet_accommodations_desc",
             "f": "json"}), 30)
        for ft in f.get("features", []):
            a = ft["attributes"]; g = ft.get("geometry") or {}
            out.append({"k": "open", "n": a.get("shelter_name") or "Open shelter", "lat": g.get("y"), "lon": g.get("x"),
                        "a": ", ".join(x for x in (a.get("address"), a.get("city")) if x), "ph": "",
                        "info": " · ".join(str(x) for x in (a.get("shelter_status"), a.get("org_name"),
                                                            a.get("pet_accommodations_desc")) if x)})
    except Exception:
        pass
    return out
