"""World Watch sky and sea: global wind at four heights (NOAA GFS), tides (NOAA CO-OPS), satellite clouds.

All sources are free and need no key. Nothing about the owner is sent: the nearest tide station is worked out here.
get_wind()   -> {"time", "run", "ni", "nj", "step", "levels": {"10m": {"u": [...], "v": [...]}, ...}}  tenths of m/s, 90N->90S, 0E->358E
get_tides(lat, lon) -> {"station", "km", "hilo": [{"t", "ft", "type"}], "now": {"t", "ft"} | None, "waterF"} or {"station": None}
get_clouds() -> PNG bytes (transparent, whole globe, plate carree, about 3-hourly)
"""
import json, math, struct, time, urllib.parse, urllib.request

UA = "world-globe/1.0"
LEVELS = {(103, 10): "10m", (100, 85000): "850", (100, 50000): "500", (100, 25000): "250"}   # ground, ~5,000 ft, ~18,000 ft, ~34,000 ft


def fetch(url, timeout=25, limit=12_000_000):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout) as r:
        return r.read(limit)


# ---------------------------------------------------------------- GRIB2 (only what GFS uses: lat/lon grid, packing 5.0 and 5.3)
def _sm(b):
    """GRIB signed number: first bit is the sign."""
    n = int.from_bytes(b, "big")
    top = 1 << (8 * len(b) - 1)
    return -(n & (top - 1)) if n & top else n


class _Bits:
    def __init__(self, b):
        self.v, self.n, self.pos = int.from_bytes(b, "big"), len(b) * 8, 0
        self.b = b

    def many(self, count, width):
        """`count` numbers of `width` bits, read through a small window so big fields stay fast."""
        if width == 0:
            return [0] * count
        b, p, mask, out = self.b, self.pos, (1 << width) - 1, []
        for _ in range(count):
            e = p + width
            hi = (e + 7) >> 3
            out.append((int.from_bytes(b[p >> 3:hi], "big") >> (hi * 8 - e)) & mask)
            p = e
        self.pos = p
        return out

    def align(self):
        self.pos = (self.pos + 7) & ~7


def _unpack(s5, s7, npts):
    tmpl = struct.unpack(">H", s5[9:11])[0]
    R = struct.unpack(">f", s5[11:15])[0]
    E, D, nb = _sm(s5[15:17]), _sm(s5[17:19]), s5[19]
    scale, dec = 2.0 ** E, 10.0 ** -D
    data = _Bits(s7[5:])
    if tmpl == 0:
        return [(R + x * scale) * dec for x in data.many(npts, nb)]
    if tmpl != 3 or s5[22] != 0:
        raise ValueError("unsupported GRIB packing %d" % tmpl)
    ng = struct.unpack(">I", s5[31:35])[0]
    wref, wbits = s5[35], s5[36]
    lref, linc, llast, lbits = struct.unpack(">I", s5[37:41])[0], s5[41], struct.unpack(">I", s5[42:46])[0], s5[46]
    order, xb = s5[47], s5[48]
    raw, p = s7[5:], 0
    first = []
    for _ in range(order):
        first.append(_sm(raw[p:p + xb])); p += xb
    low = _sm(raw[p:p + xb]); p += xb
    data.pos = p * 8
    refs = data.many(ng, nb); data.align()
    widths = [wref + w for w in data.many(ng, wbits)]; data.align()
    lens = [lref + linc * x for x in data.many(ng, lbits)]; data.align()
    lens[-1] = llast
    x = []
    for r, w, n in zip(refs, widths, lens):
        x.extend([r] * n if w == 0 else [r + v for v in data.many(n, w)])
    if len(x) != npts:
        raise ValueError("GRIB size mismatch %d/%d" % (len(x), npts))
    x[:order] = first
    if order == 1:
        for i in range(1, npts):
            x[i] += low + x[i - 1]
    else:
        for i in range(2, npts):
            x[i] += low + 2 * x[i - 1] - x[i - 2]
    return [(R + v * scale) * dec for v in x]


def grib(buf):
    """Yield (category, number, level type, level value, ni, nj, values) for each message."""
    at = 0
    while True:
        at = buf.find(b"GRIB", at)
        if at < 0:
            return
        end = at + struct.unpack(">Q", buf[at + 8:at + 16])[0]
        p, s = at + 16, {}
        while buf[p:p + 4] != b"7777" and p < end:
            n = struct.unpack(">I", buf[p:p + 4])[0]
            s[buf[p + 4]] = buf[p:p + n]
            p += n
        ni, nj = struct.unpack(">II", s[3][30:38])
        if s[3][71] != 0 or s[6][5] != 255:
            raise ValueError("unexpected GRIB grid")
        lvl = struct.unpack(">I", s[4][24:28])[0] / 10 ** _sm(s[4][23:24])
        yield s[4][9], s[4][10], s[4][22], round(lvl), ni, nj, _unpack(s[5], s[7], ni * nj)
        at = end


def get_wind(step=2):
    now, err = time.time(), None
    for back in range(4):                                       # newest model run that is already published
        run = (int(now - 3.6 * 3600) // 21600 - back) * 21600
        hour = min(384, max(0, round((now - run) / 10800) * 3))   # 3-hourly forecast closest to now
        d = time.gmtime(run)
        q = {"dir": time.strftime("/gfs.%Y%m%d/%H/atmos", d), "file": time.strftime("gfs.t%Hz.pgrb2.1p00.f", d) + "%03d" % hour,
             "var_UGRD": "on", "var_VGRD": "on", "lev_10_m_above_ground": "on", "lev_850_mb": "on", "lev_500_mb": "on", "lev_250_mb": "on"}
        try:
            buf = fetch("https://nomads.ncep.noaa.gov/cgi-bin/filter_gfs_1p00.pl?" + urllib.parse.urlencode(q))
            if buf[:4] != b"GRIB":
                raise ValueError("not published yet")
            out = {}
            for cat, num, lt, lv, ni, nj, v in grib(buf):
                name = LEVELS.get((lt, lv))
                if cat == 2 and num in (2, 3) and name:
                    out.setdefault(name, {})["u" if num == 2 else "v"] = [round(v[j * ni + i] * 10) for j in range(0, nj, step) for i in range(0, ni, step)]
            if len(out) == 4 and all(len(x) == 2 for x in out.values()):
                return {"time": run + hour * 3600, "run": run, "ni": len(range(0, ni, step)), "nj": len(range(0, nj, step)), "step": step, "levels": out}
            err = ValueError("levels missing")
        except Exception as e:
            err = e
    raise err


# ---------------------------------------------------------------- tides
_st = {"t": 0, "list": []}
COOPS = "https://api.tidesandcurrents.noaa.gov/"


def _km(a, b, c, d):
    r = math.pi / 180
    h = math.sin((c - a) * r / 2) ** 2 + math.cos(a * r) * math.cos(c * r) * math.sin((d - b) * r / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def _data(station, **kw):
    q = {"application": "globe", "datum": "MLLW", "station": station, "time_zone": "gmt", "units": "english", "format": "json", **kw}
    d = json.loads(fetch(COOPS + "api/prod/datagetter?" + urllib.parse.urlencode(q), 20))
    if "error" in d:
        raise ValueError(d["error"].get("message", "")[:100])
    return d


def _t(s):
    import calendar
    return calendar.timegm(time.strptime(s, "%Y-%m-%d %H:%M"))


def get_tides(lat, lon, max_km=120):
    if time.time() - _st["t"] > 7 * 86400:
        d = json.loads(fetch(COOPS + "mdapi/prod/webapi/stations.json?type=tidepredictions", 40))
        _st["list"] = [(s["id"], s["name"], float(s["lat"]), float(s["lng"]), s.get("state") or "") for s in d["stations"]]
        _st["t"] = time.time()
    best = min(_st["list"], key=lambda s: _km(lat, lon, s[2], s[3]))
    km = _km(lat, lon, best[2], best[3])
    if km > max_km:
        return {"station": None}
    begin = time.strftime("%Y%m%d %H:%M", time.gmtime(time.time() - 9 * 3600))
    p = _data(best[0], product="predictions", interval="hilo", begin_date=begin, range=66)
    out = {"id": best[0], "station": best[1], "state": best[4], "lat": best[2], "lon": best[3], "km": round(km, 1), "now": None, "waterF": None,
           "hilo": [{"t": _t(x["t"]), "ft": round(float(x["v"]), 1), "type": x["type"]} for x in p["predictions"]]}
    try:                                    # NOAA's own half-hourly curve; smaller stations only publish highs and lows
        out["curve"] = [[_t(x["t"]), float(x["v"])] for x in _data(best[0], product="predictions", interval="30", begin_date=begin, range=42)["predictions"]]
    except Exception:
        out["curve"] = []
    for key, product in (("now", "water_level"), ("waterF", "water_temperature")):      # only some stations measure these
        try:
            x = _data(best[0], product=product, date="latest")["data"][0]
            out[key] = {"t": _t(x["t"]), "ft": round(float(x["v"]), 1)} if key == "now" else round(float(x["v"]))
        except Exception:
            pass
    return out


def get_clouds():
    b = fetch("https://clouds.matteason.co.uk/images/2048x1024/clouds-alpha.png")
    if b[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a picture")
    return b


if __name__ == "__main__":       # self-test: compare the decoded wind with PacIOOS's copy of the same model
    t = time.time(); w = get_wind()
    print("wind for", time.strftime("%a %H:%M UTC", time.gmtime(w["time"])), "run", time.strftime("%d %HZ", time.gmtime(w["run"])), "%.1fs" % (time.time() - t), {k: max(map(abs, v["u"])) / 10 for k, v in w["levels"].items()})
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(w["time"]))
    bad = n = 0; worst = 0
    for var, k in (("ugrd10m", "u"), ("vgrd10m", "v")):
        d = json.loads(fetch("https://pae-paha.pacioos.hawaii.edu/erddap/griddap/ncep_global.json?" + urllib.parse.quote("%s[(%s)][(-80):10:(80)][(0):20:(340)]" % (var, iso), safe="[]():,"), 40))
        diff = []
        for _, la, lo, v in d["table"]["rows"]:
            mine = w["levels"]["10m"][k][round((90 - la) / 2) * w["ni"] + round(lo / 2) % w["ni"]] / 10
            diff.append(abs(mine - v))
        diff.sort(); print(var, len(diff), "points, median difference %.2f, 95%% under %.2f m/s" % (diff[len(diff) // 2], diff[int(len(diff) * .95)]))
    x = get_tides(40.70, -74.01)  # test: New York harbor; print({k: v for k, v in x.items() if k != "hilo"}, len(x["hilo"]), x["hilo"][:3])
    print("inland:", get_tides(39.7, -105.0)); print("clouds", len(get_clouds()))
