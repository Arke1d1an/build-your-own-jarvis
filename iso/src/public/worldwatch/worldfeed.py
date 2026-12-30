#!/usr/bin/env python3
"""World Watch feed helper (Jarvis project). Serves the globe page and its feeds at /hud/world/*.

Fetches public, keyless feeds for the globe page, caches them so the free limits are respected,
and trims them to what the page needs:
  /hud/world/map           the globe page (also /hud/world/sky.js, /hud/world/emergency, /hud/world/sw.js)
  /hud/world/health        ok
  /hud/world/global        all aircraft worldwide (OpenSky anonymous; cached 15 min = <=96 calls/day, limit 400 credits)
  /hud/world/near?lat&lon&r aircraft within r nm (<=250) of a point (adsb.lol, ODbL; cached 10 s per area)
  /hud/world/radio         geo-tagged radio stations (Radio Browser; cached 6 h)
  /hud/world/stream/<uuid> plays an http-only station through https (only Radio Browser stations, public IPs only)
  /hud/world/local/alerts  NWS weather alerts at the home point (US only)
  /hud/world/local/news    local news from the RSS feeds you list in WW_NEWS_FEEDS (optional)
  /hud/world/tv/lineup     your HDHomeRun's channels (antenna; ATSC 1.0 ones play; ATSC 3.0 AC-4 / DRM ones are listed as not playable)
  /hud/world/tv/watch/<ch> starts (or joins) a live conversion of channel <ch> (e.g. 5.1) and returns its HLS playlist URL
  /hud/world/tv/hls/<ch>/<file>  the HLS playlist/segments (RAM, /dev/shm/worldtv). A channel stops 45 s after the last viewer.
Settings (environment): WW_HOME="lat,lon,name"  WW_NEWS_FEEDS="Name|https://...rss;Name|https://..."
  WW_HDHR_IP (optional; found on the network otherwise)  WW_TV_ENCODER (h264_nvenc | h264_vaapi | libx264)  WW_BIND, WW_PORT
No keys, no user data stored.
"""
import gzip, http.client, ipaddress, json, os, re, shutil, socket, subprocess, threading, time, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import worldsky as SKY      # wind, tides, clouds
import worldextra as X   # weather at a point, emergency places, offline emergency card

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(os.environ.get("WW_PORT", "8790"))
BIND = os.environ.get("WW_BIND", "127.0.0.1")
UA = "WorldWatch/3.0 (Jarvis project; self-hosted globe)"
RB_SERVERS = ["de1.api.radio-browser.info", "de2.api.radio-browser.info", "fi1.api.radio-browser.info"]
MAX_STREAMS = 6

_cache, _lock = {}, threading.Lock()
_streams = threading.BoundedSemaphore(MAX_STREAMS)
_stations = {}  # uuid -> url_resolved


def fetch_json(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def cached(key, ttl, fn):
    """Return (data, age_s). Serves the stale copy if a refresh fails (e.g. 429)."""
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1], int(time.time() - hit[0])
    try:
        data = fn()
    except Exception as e:
        if hit:
            return hit[1], int(time.time() - hit[0])
        raise e
    with _lock:
        _cache[key] = (time.time(), data)
        if len(_cache) > 400:  # drop the oldest "near" areas
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:100]:
                _cache.pop(k, None)
    return data, 0


def trim_adsb(ac):
    out = []
    for a in ac:
        if a.get("lat") is None:
            continue
        alt = a.get("alt_baro")
        out.append({"h": a.get("hex"), "f": (a.get("flight") or "").strip(), "r": a.get("r"), "t": a.get("t"),
                    "d": a.get("desc"), "lat": a["lat"], "lon": a["lon"],
                    "alt": 0 if alt == "ground" else alt, "gs": a.get("gs"), "trk": a.get("track"),
                    "sq": a.get("squawk"), "em": a.get("emergency"),
                    "vr": a.get("baro_rate") if a.get("baro_rate") is not None else a.get("geom_rate")})
    return out


def get_global():
    d = fetch_json("https://opensky-network.org/api/states/all", timeout=40)
    out = []
    for s in d.get("states") or []:
        if s[5] is None or s[6] is None:
            continue
        alt_m = s[13] if s[13] is not None else s[7]
        out.append([s[0], (s[1] or "").strip(), round(s[6], 4), round(s[5], 4),
                    round(alt_m * 3.28084) if alt_m is not None else 0,  # feet, like adsb.lol
                    round(s[9] * 1.94384) if s[9] is not None else 0,  # knots
                    round(s[10]) if s[10] is not None else 0, s[2], 1 if s[8] else 0,
                    round(s[11] * 196.85) if s[11] is not None else 0,  # vertical rate, ft/min
                    s[14] or ""])                                         # squawk
    return {"time": d.get("time"), "cols": ["h", "f", "lat", "lon", "alt", "gs", "trk", "country", "gnd", "vr", "sq"], "ac": out}


# ---------------------------------------------------------------- home point (set in setup) + quakes
def _home():
    try:
        la, lo, *nm = os.environ.get("WW_HOME", "").split(",", 2)
        return float(la), float(lo), (nm[0].strip() if nm else "home") or "home"
    except ValueError:
        return 0.0, 0.0, "home"


HOME = _home()
LOCAL = HOME[:2]


def get_alerts():
    req = urllib.request.Request("https://api.weather.gov/alerts/active?point=%s,%s" % LOCAL,
                                 headers={"User-Agent": UA, "Accept": "application/geo+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        d = json.loads(r.read())
    return {"alerts": [{"event": f["properties"].get("event"), "headline": f["properties"].get("headline"),
                        "severity": f["properties"].get("severity"), "ends": f["properties"].get("ends") or f["properties"].get("expires"),
                        "desc": (f["properties"].get("description") or "")[:1200]} for f in d.get("features", [])]}


def get_quakes():
    d = fetch_json("https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/2.5_day.geojson")
    return {"quakes": [{"id": f["id"], "mag": f["properties"].get("mag"), "place": f["properties"].get("place"),
                        "t": f["properties"].get("time"), "url": f["properties"].get("url"), "tsunami": f["properties"].get("tsunami"),
                        "lon": f["geometry"]["coordinates"][0], "lat": f["geometry"]["coordinates"][1],
                        "depth": f["geometry"]["coordinates"][2]} for f in d.get("features", [])]}


# ---------------------------------------------------------------- ships (keyless: Finland's Digitraffic AIS, Baltic Sea)
# aisstream.io closed to new keys (shuts 31 Dec 2026). For worldwide ships later: own AIS receiver + AISHub key.
DT_HDR = {"User-Agent": UA, "Digitraffic-User": "JarvisWorldWatch/1.0", "Accept-Encoding": "gzip"}


def dt_json(url):
    req = urllib.request.Request(url, headers=DT_HDR)
    with urllib.request.urlopen(req, timeout=30) as r:
        b = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            b = gzip.decompress(b)
    return json.loads(b)


def get_ships():
    meta, _ = cached("shipmeta", 1800, lambda: {v["mmsi"]: v for v in dt_json("https://meri.digitraffic.fi/api/ais/v1/vessels")})
    out = []
    for f in dt_json("https://meri.digitraffic.fi/api/ais/v1/locations").get("features", []):
        p, (lon, lat) = f["properties"], f["geometry"]["coordinates"][:2]
        m = meta.get(p["mmsi"], {})
        hd = p.get("heading")
        out.append({"id": p["mmsi"], "lat": lat, "lon": lon, "sog": p.get("sog") or 0, "cog": p.get("cog") or 0,
                    "hd": hd if hd is not None and hd < 360 else p.get("cog") or 0, "ns": p.get("navStat"),
                    "t": (p.get("timestampExternal") or 0) / 1000, "n": (m.get("name") or "").strip(), "st": m.get("shipType") or 0,
                    "dest": (m.get("destination") or "").strip(), "cs": m.get("callSign") or "", "imo": m.get("imo") or 0,
                    "len": (m.get("referencePointA") or 0) + (m.get("referencePointB") or 0)})
    return {"src": "Digitraffic (Finnish Transport Infrastructure Agency, CC BY 4.0)", "ships": out}


# ---------------------------------------------------------------- conflicts (GDELT 2.0 event exports, every 15 min, no key)
CAMEO = {"14": "Protest", "18": "Assault", "19": "Fighting", "20": "Mass violence"}
_gdelt = {}  # file url -> list of events (keeps the last 4 hours of 15-min files)


def get_conflicts():
    import calendar, csv, io, zipfile
    lines = urllib.request.urlopen(urllib.request.Request("https://data.gdeltproject.org/gdeltv2/lastupdate.txt",
                                                          headers={"User-Agent": UA}), timeout=20).read().decode().split("\n")
    last = lines[0].split()[2].replace("http://", "https://")
    stamp = calendar.timegm(time.strptime(re.search(r"(\d{14})", last).group(1), "%Y%m%d%H%M%S"))
    want = [last.replace(re.search(r"(\d{14})", last).group(1), time.strftime("%Y%m%d%H%M%S", time.gmtime(stamp - 900 * i)))
            for i in range(16)]
    for u in want:
        if u in _gdelt:
            continue
        try:
            z = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=30).read()))
            evs = []
            for x in csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8", errors="replace"), delimiter="\t"):
                root = x[28][:2]
                if root not in CAMEO or not x[56] or not x[57] or (root != "14" and x[29] != "4"):
                    continue
                evs.append({"id": x[0], "cat": CAMEO[root], "code": x[26], "a1": x[6], "a2": x[16], "place": x[52],
                            "lat": float(x[56]), "lon": float(x[57]), "gs": float(x[30] or 0), "n": int(x[31] or 1),
                            "url": x[60] if x[60].startswith("http") else "", "t": calendar.timegm(time.strptime(x[59], "%Y%m%d%H%M%S"))})
            _gdelt[u] = evs
        except Exception:
            _gdelt[u] = []
    for u in list(_gdelt):
        if u not in want:
            _gdelt.pop(u)
    # merge the same story at the same place: keep one point, count the reports
    merged = {}
    for u in want:
        for e in _gdelt.get(u, []):
            k = (e["cat"], round(e["lat"], 1), round(e["lon"], 1), e["url"])
            if k in merged:
                merged[k]["n"] += e["n"]
            else:
                merged[k] = dict(e)
    return {"src": "GDELT 2.0 (news-derived; locations are approximate)", "events": sorted(merged.values(), key=lambda e: -e["t"])[:1500]}


NEWS_FEEDS = [tuple(x.split("|", 1)) for x in os.environ.get("WW_NEWS_FEEDS", "").split(";") if "|https://" in x]


def get_news():
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime
    items = []
    for src, url in NEWS_FEEDS:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 " + UA})
            with urllib.request.urlopen(req, timeout=15) as r:
                root = ET.fromstring(r.read())
            for it in root.iter("item"):
                link = (it.findtext("link") or "").strip()
                if not link.startswith("https://"):
                    continue
                try:
                    ts = parsedate_to_datetime(it.findtext("pubDate")).timestamp()
                except Exception:
                    ts = 0
                enc = it.find("enclosure")
                img = enc.get("url") if enc is not None and (enc.get("url") or "").startswith("https://") else ""
                items.append({"src": src, "title": (it.findtext("title") or "").strip()[:200], "link": link,
                              "desc": re.sub(r"<[^>]+>", "", it.findtext("description") or "").strip()[:300], "t": ts, "img": img})
        except Exception:
            continue
    items.sort(key=lambda x: -x["t"])
    return {"items": items[:60]}


def get_radio():
    last = None
    for host in RB_SERVERS:
        try:
            q = urllib.parse.urlencode({"has_geo_info": "true", "hidebroken": "true", "order": "clickcount",
                                        "reverse": "true", "limit": "12000"})
            rows = fetch_json("https://%s/json/stations/search?%s" % (host, q), timeout=60)
            out = []
            for s in rows:
                u = s.get("url_resolved") or s.get("url") or ""
                if not u.startswith(("http://", "https://")) or s.get("geo_lat") is None:
                    continue
                _stations[s["stationuuid"]] = u
                out.append({"id": s["stationuuid"], "n": (s.get("name") or "").strip()[:80],
                            "c": s.get("country") or "", "cc": s.get("countrycode") or "",
                            "st": s.get("state") or "", "lat": s["geo_lat"], "lon": s["geo_long"],
                            "tags": (s.get("tags") or "")[:80], "codec": s.get("codec") or "",
                            "br": s.get("bitrate") or 0, "u": u if u.startswith("https://") else "",
                            "hls": s.get("hls") or 0, "fav": (s.get("favicon") or "")[:300],
                            "home": (s.get("homepage") or "")[:300], "votes": s.get("votes") or 0})
            return {"server": host, "stations": out}
        except Exception as e:
            last = e
    raise last


# ---------------------------------------------------------------- HDHomeRun live TV
HDHR_IP = os.environ.get("WW_HDHR_IP", "")   # optional; otherwise found through SiliconDust's discover service
HDHR_MAC_ID = os.environ.get("WW_HDHR_ID", "")
FFMPEG = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"
ENC = os.environ.get("WW_TV_ENCODER", "libx264")
ENC_ARGS = ["-c:v", "h264_nvenc", "-preset", "p4"] if ENC == "h264_nvenc" else ["-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency"]
TV_DIR = "/dev/shm/worldtv"
TV_MAX = 2                          # at most 2 of the 4 tuners for the globe, so the HDHomeRun app/Plex keep 2
TV_IDLE = 45
_tv, _tv_lock = {}, threading.Lock()   # ch -> {"proc", "seen", "dir", "started"}


def hdhr_base():
    global HDHR_IP
    for ip in (HDHR_IP, None):
        if ip is None:  # moved? ask SiliconDust's discover service which local IP it has now
            try:
                for d in fetch_json("https://ipv4-api.hdhomerun.com/discover", timeout=8):
                    if d.get("LocalIP") and (not HDHR_MAC_ID or d.get("DeviceID") == HDHR_MAC_ID):
                        ip = HDHR_IP = d["LocalIP"]
                        break
            except Exception:
                pass
        if ip:
            try:
                fetch_json("http://%s/discover.json" % ip, timeout=4)
                return "http://" + ip
            except Exception:
                continue
    raise RuntimeError("HDHomeRun not reachable")


def tv_lineup():
    base = hdhr_base()
    out = []
    for c in fetch_json(base + "/lineup.json", timeout=10):
        ok = c.get("VideoCodec") in ("MPEG2", "H264") and c.get("AudioCodec") in ("AC3", "AAC", "MPEG") and not c.get("DRM")
        why = "" if ok else ("DRM-locked" if c.get("DRM") else "ATSC 3.0 (%s/%s) not supported yet" % (c.get("VideoCodec"), c.get("AudioCodec")))
        out.append({"ch": c.get("GuideNumber"), "n": c.get("GuideName"), "hd": c.get("HD", 0), "ok": ok, "why": why})
    return {"device": "HDHomeRun", "channels": out}


def tv_reaper():
    while True:
        time.sleep(10)
        with _tv_lock:
            for ch, s in list(_tv.items()):
                dead = s["proc"].poll() is not None
                if dead or time.time() - s["seen"] > TV_IDLE:
                    if not dead:
                        s["proc"].terminate()
                        try:
                            s["proc"].wait(5)
                        except Exception:
                            s["proc"].kill()
                    shutil.rmtree(s["dir"], ignore_errors=True)
                    _tv.pop(ch, None)


def tv_watch(ch):
    if not re.fullmatch(r"\d{1,3}\.\d{1,2}", ch):
        raise ValueError("bad channel")
    with _tv_lock:
        s = _tv.get(ch)
        if s and s["proc"].poll() is None:
            s["seen"] = time.time()
            return s
        if len([x for x in _tv.values() if x["proc"].poll() is None]) >= TV_MAX:
            raise RuntimeError("busy: %d channels already playing on the globe (limit %d)" % (len(_tv), TV_MAX))
    lineup = {c["ch"]: c for c in cached("tvlineup", 3600, tv_lineup)[0]["channels"]}
    if ch not in lineup or not lineup[ch]["ok"]:
        raise ValueError("channel not playable: " + (lineup.get(ch, {}).get("why") or "not in lineup"))
    d = os.path.join(TV_DIR, ch.replace(".", "_"))
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d, exist_ok=True)
    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-loglevel", "error", "-fflags", "+genpts+discardcorrupt",
           "-analyzeduration", "3M", "-probesize", "5M",
           "-i", "%s:5004/auto/v%s" % (hdhr_base(), ch),
           "-map", "0:v:0", "-map", "0:a:0", "-vf", "yadif=mode=0:deint=interlaced,scale=-2:720",
           *ENC_ARGS, "-b:v", "3500k", "-maxrate", "4500k", "-bufsize", "7000k",
           "-g", "60", "-bf", "0", "-forced-idr", "1", "-force_key_frames", "expr:gte(t,n_forced*2)",
           "-c:a", "aac", "-b:a", "160k", "-ac", "2",
           "-f", "hls", "-hls_time", "2", "-hls_list_size", "8", "-hls_flags", "delete_segments+omit_endlist+independent_segments",
           os.path.join(d, "index.m3u8")]
    log = open(os.path.join(TV_DIR, "tv.log"), "a")
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    s = {"proc": proc, "seen": time.time(), "dir": d, "started": time.time()}
    with _tv_lock:
        _tv[ch] = s
    return s


def public_ip(host, port):
    """Resolve host and return one address only if every address is a public one (no LAN/loopback)."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips = [i[4][0] for i in infos]
    if not ips or not all(ipaddress.ip_address(ip).is_global for ip in ips):
        raise ValueError("not a public address")
    return ips[0]


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    server_version = "WorldWatch"

    def log_message(self, *a):
        pass

    def _json(self, code, obj, age=0, max_age=5):
        b = json.dumps(obj, separators=(",", ":")).encode()
        gz = len(b) > 2048 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:
            b = gzip.compress(b, 5)
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "max-age=%d" % max_age)
        self.send_header("X-Cache-Age", str(age))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        p, q = u.path, urllib.parse.parse_qs(u.query)
        try:
            if p == "/hud/world/health":
                return self._json(200, {"ok": True})
            if p in ("/hud/world/map", "/hud/world/map/", "/hud/world/sky.js", "/hud/world/emergency", "/hud/world/sw.js"):
                return self.page(p)
            # ---- weather / emergency (worldextra.py)
            def ll(nd=2):
                la, lo = float(q["lat"][0]), float(q["lon"][0])
                if not (-90 <= la <= 90 and -180 <= lo <= 180):
                    raise ValueError("bad lat/lon")
                return round(la, nd), round(lo, nd)
            if p == "/hud/world/weather":
                la, lo = ll(2)
                d, age = cached("wx%.2f,%.2f" % (la, lo), 600, lambda: X.get_weather(la, lo))
                return self._json(200, d, age, 120)
            if p == "/hud/world/wind":
                d, age = cached("wind", 3000, SKY.get_wind)
                return self._json(200, d, age, 600)
            if p == "/hud/world/tides":
                la, lo = ll(2)
                d, age = cached("tide%.2f,%.2f" % (la, lo), 600, lambda: SKY.get_tides(la, lo))
                return self._json(200, d, age, 300)
            if p == "/hud/world/clouds.png":
                b, age = cached("clouds", 3600, SKY.get_clouds)
                self.send_response(200); self.send_header("Content-Type", "image/png"); self.send_header("Cache-Control", "max-age=1800")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
                return
            if p == "/hud/world/radar":
                d, age = cached("radar", 300, X.get_radar)
                return self._json(200, d, age, 120)
            if p == "/hud/world/emergency/places":
                la, lo = ll(1)
                d, age = cached("places%.1f,%.1f" % (la, lo), 86400, lambda: X.get_places(la, lo))
                return self._json(200, d, age, 3600)
            if p == "/hud/world/global":
                d, age = cached("global", 900, get_global)
                return self._json(200, d, age, 60)
            if p == "/hud/world/near":
                lat = max(-90.0, min(90.0, float(q["lat"][0])))
                lon = ((float(q["lon"][0]) + 180) % 360) - 180
                r = int(max(25, min(250, float(q.get("r", ["250"])[0]))) // 25 * 25)
                lat, lon = round(lat * 2) / 2, round(lon * 2) / 2  # 0.5 deg grid so viewers share cache
                key = "near:%s:%s:%s" % (lat, lon, r)
                d, age = cached(key, 10, lambda: trim_adsb(
                    fetch_json("https://api.adsb.lol/v2/point/%s/%s/%s" % (lat, lon, r)).get("ac") or []))
                return self._json(200, {"lat": lat, "lon": lon, "r": r, "ac": d}, age, 5)
            if p == "/hud/world/radio":
                d, age = cached("radio", 6 * 3600, get_radio)
                return self._json(200, d, age, 3600)
            if p.startswith("/hud/world/stream/"):
                return self.stream(p.rsplit("/", 1)[1])
            if p == "/hud/world/local/alerts":
                d, age = cached("alerts", 180, get_alerts)
                return self._json(200, d, age, 60)
            if p == "/hud/world/local/news":
                d, age = cached("news", 300, get_news)
                return self._json(200, d, age, 120)
            if p == "/hud/world/ships":
                d, age = cached("ships", 30, get_ships)
                return self._json(200, d, age, 15)
            if p == "/hud/world/conflicts":
                d, age = cached("conflicts", 600, get_conflicts)
                return self._json(200, d, age, 120)
            if p == "/hud/world/quakes":
                d, age = cached("quakes", 120, get_quakes)
                return self._json(200, d, age, 60)
            if p == "/hud/world/tv/lineup":
                d, age = cached("tvlineup", 3600, tv_lineup)
                with _tv_lock:
                    playing = [c for c, s in _tv.items() if s["proc"].poll() is None]
                return self._json(200, dict(d, playing=playing, limit=TV_MAX), age, 30)
            if p.startswith("/hud/world/tv/watch/"):
                ch = p.rsplit("/", 1)[1]
                try:
                    s = tv_watch(ch)
                except (ValueError, RuntimeError) as e:
                    return self._json(409, {"error": str(e)})
                pl = os.path.join(s["dir"], "index.m3u8")
                for _ in range(60):  # wait up to ~15 s for the first segments
                    if os.path.exists(pl) and open(pl).read().count("#EXTINF") >= 2:
                        break
                    if s["proc"].poll() is not None:
                        return self._json(502, {"error": "tuner/converter stopped (no signal or no free tuner?)"})
                    time.sleep(0.25)
                else:  # nothing usable came in: almost always weak antenna reception on that channel
                    sig = ""
                    try:
                        for t in fetch_json(hdhr_base() + "/status.json", timeout=4):
                            if t.get("VctNumber") == ch:
                                sig = " (signal %s%%, quality %s%%, symbol quality %s%%)" % (
                                    t.get("SignalStrengthPercent"), t.get("SignalQualityPercent"), t.get("SymbolQualityPercent"))
                    except Exception:
                        pass
                    with _tv_lock:
                        _tv.pop(ch, None)
                    s["proc"].kill()
                    shutil.rmtree(s["dir"], ignore_errors=True)
                    return self._json(502, {"error": "the antenna isn't picking this channel up cleanly right now" + sig})
                return self._json(200, {"ch": ch, "url": "/hud/world/tv/hls/%s/index.m3u8" % ch}, 0, 0)
            m = re.fullmatch(r"/hud/world/tv/hls/(\d{1,3}\.\d{1,2})/(index\.m3u8|index\d+\.ts)", p)
            if m:
                with _tv_lock:
                    s = _tv.get(m.group(1))
                    if s:
                        s["seen"] = time.time()
                f = s and os.path.join(s["dir"], m.group(2))
                if not f or not os.path.exists(f):
                    return self._json(404, {"error": "not playing"})
                b = open(f, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.apple.mpegurl" if f.endswith(".m3u8") else "video/mp2t")
                self.send_header("Content-Length", str(len(b)))
                self.send_header("Cache-Control", "no-cache" if f.endswith(".m3u8") else "max-age=60")
                self.end_headers()
                self.wfile.write(b)
                return
            return self._json(404, {"error": "not found"})
        except Exception as e:
            try:
                self._json(502, {"error": str(e)[:200]})
            except Exception:
                pass

    def page(self, p):
        fn, ct = {"sky.js": ("sky.js", "text/javascript"), "sw.js": ("sw.js", "text/javascript"),
                  "emergency": ("emergency.html", "text/html; charset=utf-8")}.get(p.rstrip("/").rsplit("/", 1)[1],
                                                                                ("worldmap.html", "text/html; charset=utf-8"))
        b = open(os.path.join(HERE, fn), "rb").read()
        if fn.endswith(".html"):   # the home point from setup, used until the browser shares its location
            home = json.dumps({"lat": HOME[0], "lon": HOME[1], "name": HOME[2]})
            b = re.sub(rb"/\*HOME\*/.*?/\*END\*/", home.encode().replace(b"\\", b"\\\\"), b, count=1)
        self.send_response(200); self.send_header("Content-Type", ct); self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def stream(self, uuid):
        if not all(c in "0123456789abcdef-" for c in uuid) or len(uuid) != 36:
            return self._json(400, {"error": "bad id"})
        url = _stations.get(uuid)
        if not url:  # page loaded before a restart: look it up once
            for host in RB_SERVERS:
                try:
                    rows = fetch_json("https://%s/json/stations/byuuid/%s" % (host, uuid))
                    if rows:
                        url = _stations[uuid] = rows[0].get("url_resolved") or rows[0].get("url")
                    break
                except Exception:
                    continue
        if not url:
            return self._json(404, {"error": "unknown station"})
        if not _streams.acquire(blocking=False):
            return self._json(503, {"error": "too many streams"})
        try:
            for _ in range(4):  # follow up to 3 redirects, each checked again
                pu = urllib.parse.urlparse(url)
                port = pu.port or (443 if pu.scheme == "https" else 80)
                ip = public_ip(pu.hostname, port)
                if pu.scheme == "https":
                    c = http.client.HTTPSConnection(pu.hostname, port, timeout=20)
                else:
                    c = http.client.HTTPConnection(ip, port, timeout=20)  # connect to the checked address
                path = (pu.path or "/") + ("?" + pu.query if pu.query else "")
                c.request("GET", path, headers={"Host": pu.netloc, "User-Agent": UA, "Icy-MetaData": "0"})
                r = c.getresponse()
                if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                    url = urllib.parse.urljoin(url, r.getheader("Location"))
                    c.close()
                    continue
                break
            else:
                return self._json(502, {"error": "too many redirects"})
            if r.status != 200:
                return self._json(502, {"error": "station said %s" % r.status})
            self.send_response(200)
            self.send_header("Content-Type", r.getheader("Content-Type") or "audio/mpeg")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            started = time.time()
            while time.time() - started < 6 * 3600:
                chunk = r.read(8192)
                if not chunk:
                    break
                self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            try:
                self._json(502, {"error": str(e)[:200]})
            except Exception:
                pass
        finally:
            _streams.release()


if __name__ == "__main__":
    try:
        subprocess.run(["pkill", "-f", TV_DIR + "/"], check=False)  # converters left by an earlier run would hold tuners
    except FileNotFoundError:
        pass
    shutil.rmtree(TV_DIR, ignore_errors=True)
    os.makedirs(TV_DIR, exist_ok=True)
    threading.Thread(target=tv_reaper, daemon=True).start()
    ThreadingHTTPServer.daemon_threads = True
    ThreadingHTTPServer((BIND, PORT), H).serve_forever()
