# The "always watching" layer of the network map. Imported and started by hands_hub.py.
#   * remembers every device ever seen on your network (first/last seen, maker, what it is)
#   * the moment a new device joins: raises an alert and identifies it (maker from the IEEE list, open services, web page
#     title, Google Cast / Samsung / UPnP model + firmware, SNMP description + temperature sensors, Windows name)
#   * watches your machines: going offline/online, temperatures past their limits
#   * firmware + updates for every machine it can read (BIOS, NIC/disk firmware, OS version, waiting updates), every 6 h
#   * carries out the owner's power commands from the map (only those listed by controls(); the bridge checks the owner)
# Read-only everywhere except power(); probes are the same kind of traffic a phone's network-scanner app sends.
import ipaddress, json, os, re, socket, ssl, struct, subprocess, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor

import vault
import telemetry as T

DATA = os.path.join(vault.DATA, "hands")
LANDIR = os.path.join(vault.DATA, "lan")       # written by the optional lanscan helper (host network, Linux)
DB = os.path.join(DATA, "devices.json")
KNOWN = os.path.join(DATA, "known.json")
LAN = os.environ.get("JARVIS_LAN", "")
LOCK = threading.RLock()
REG = {"devices": {}, "baseline": False}       # key (mac, or ip:<ip> when the MAC can't be seen) -> record
EVENTS = []                                     # newest last, max 120
HUB = None
_ctx = ssl.create_default_context(); _ctx.check_hostname = False; _ctx.verify_mode = ssl.CERT_NONE


def name():
    try:
        import brain
        return brain.config().get("name") or "Jarvis"
    except Exception: return "Jarvis"


def _load():
    global REG
    try: REG = vault.read_json(DB + ".enc", "devices", None) or REG
    except Exception: pass
    REG.setdefault("devices", {}); REG.setdefault("baseline", False)
    try: EVENTS.extend(REG.get("events", [])[-120:])
    except Exception: pass


def _save():
    with LOCK:
        REG["events"] = EVENTS[-120:]
        vault.write_json(DB + ".enc", "devices", REG)


_last_ev = {}


def event(level, text, key=None, cooldown=0):
    """level: info | new | warn | crit | action. cooldown: seconds before the same key may fire again."""
    k = key or text
    if cooldown and time.time() - _last_ev.get(k, 0) < cooldown: return
    _last_ev[k] = time.time()
    with LOCK:
        EVENTS.append({"t": int(time.time()), "level": level, "text": text, "key": key})
        del EVENTS[:-120]
    try: HUB and HUB.log("EVENT %s %s" % (level, text))
    except Exception: pass


# ------------------------------------------------------------------ maker (IEEE list, Debian's ieee-data package)
_OUI = None


def vendor(mac):
    global _OUI
    if not mac or ":" not in mac: return ""
    if _OUI is None:
        _OUI = {}
        for fn in ("/usr/share/ieee-data/oui.csv", "/usr/share/ieee-data/mam.csv", "/usr/share/ieee-data/oui36.csv"):
            try:
                for ln in open(fn, encoding="utf-8", errors="replace"):
                    p = ln.split(",", 3)
                    if len(p) >= 3 and re.fullmatch(r"[0-9A-F]{6,9}", p[1]): _OUI[p[1]] = p[2].strip('" ')
            except Exception: pass
    h = mac.replace(":", "").upper()
    if int(h[1], 16) & 2: return "Private (randomised) address"
    if h.startswith("BC2411"): return "Proxmox virtual machine"
    for n in (9, 7, 6):
        if h[:n] in _OUI: return _OUI[h[:n]]
    return ""


# ------------------------------------------------------------------ probes
PORTS = {21: "FTP", 22: "SSH", 23: "Telnet", 53: "DNS", 80: "Web", 139: "Windows names", 443: "Web (secure)", 445: "File sharing (SMB)",
         515: "Printer (LPD)", 548: "Mac file sharing", 554: "Camera stream (RTSP)", 631: "Printer (IPP)", 1883: "Smart-home (MQTT)",
         3389: "Remote Desktop", 5000: "Web / UPnP", 5900: "Screen sharing (VNC)", 7000: "AirPlay", 8001: "Samsung TV control",
         8006: "Proxmox", 8008: "Google Cast", 8009: "Google Cast", 8080: "Web (alt)", 8443: "Web (secure, alt)", 8888: "Web (alt)",
         9100: "Printer (raw)", 32400: "Plex", 49152: "UPnP", 62078: "Apple device sync"}


def _port(ip, p, t=0.7):
    try:
        with socket.create_connection((ip, p), timeout=t): return True
    except Exception: return False


def _http(url, t=3, limit=65536):
    req = urllib.request.Request(url, headers={"User-Agent": "assistant-LAN-probe/2.0"})
    with urllib.request.urlopen(req, timeout=t, context=_ctx) as r:
        return r.status, dict(r.headers), r.read(limit).decode("utf-8", "replace")


def _web(ip, ports):
    out = {}
    for p in (80, 8080, 8000, 8888, 5000, 443, 8443):
        if p not in ports: continue
        try:
            st, hd, body = _http(("https" if p in (443, 8443) else "http") + "://%s:%d/" % (ip, p))
            m = re.search(r"<title[^>]*>(.*?)</title>", body, re.I | re.S)
            out[str(p)] = {k: v for k, v in {"server": hd.get("Server"), "title": m and re.sub(r"\s+", " ", m.group(1)).strip()[:80], "status": st}.items() if v}
        except urllib.error.HTTPError as e:
            out[str(p)] = {k: v for k, v in {"server": e.headers.get("Server"), "status": e.code}.items() if v}
        except Exception: pass
    return out


def _cast(ip):
    try:
        j = json.loads(_http("http://%s:8008/setup/eureka_info?params=name,build_info,device_info" % ip)[2])
        di, bi = j.get("device_info") or {}, j.get("build_info") or {}
        return {k: v for k, v in {"name": j.get("name"), "model": di.get("model_name") or di.get("product_name"), "maker": di.get("manufacturer"),
                                  "firmware": bi.get("cast_build_revision") or j.get("cast_build_revision") or bi.get("system_build_number"),
                                  "release": bi.get("release_track")}.items() if v}
    except Exception: return {}


def _samsung(ip):
    try:
        j = json.loads(_http("http://%s:8001/api/v2/" % ip)[2]); d = j.get("device") or {}
        return {k: v for k, v in {"name": d.get("name"), "model": d.get("modelName"), "os": d.get("OS"), "firmware": d.get("firmwareVersion"),
                                  "resolution": d.get("resolution"), "power": d.get("PowerState")}.items() if v and v != "Unknown"}
    except Exception: return {}


# --- SNMP v2c (community "public", read-only GET / GETNEXT), no libraries
def _ber_len(n): return bytes([n]) if n < 128 else (bytes([0x81, n]) if n < 256 else bytes([0x82, n >> 8, n & 255]))
def _tlv(t, v): return bytes([t]) + _ber_len(len(v)) + v
def _bint(i): return _tlv(2, i.to_bytes(max(1, (i.bit_length() + 8) // 8), "big", signed=True))


def _boid(s):
    p = [int(x) for x in s.split(".")]; out = bytes([40 * p[0] + p[1]])
    for x in p[2:]:
        g = [x & 0x7f]; x >>= 7
        while x: g.append(0x80 | (x & 0x7f)); x >>= 7
        out += bytes(reversed(g))
    return _tlv(6, out)


def _parse(b, i=0):
    t = b[i]; n = b[i + 1]; i += 2
    if n & 0x80: k = n & 0x7f; n = int.from_bytes(b[i:i + k], "big"); i += k
    v = b[i:i + n]
    if t in (0x30, 0xa0, 0xa1, 0xa2, 0xa3):
        items, j = [], 0
        while j < len(v): x, j = _parse(v, j); items.append(x)
        return (t, items), i + n
    return (t, v), i + n


def _oidstr(v):
    p = [v[0] // 40, v[0] % 40]; x = 0
    for c in v[1:]:
        x = (x << 7) | (c & 0x7f)
        if not c & 0x80: p.append(x); x = 0
    return ".".join(map(str, p))


def _val(t, v):
    if t == 4: return v.decode("utf-8", "replace").strip("\x00 ")
    if t in (2, 0x41, 0x42, 0x43, 0x46): return int.from_bytes(v, "big", signed=(t == 2))
    if t == 6: return _oidstr(v)
    return None


def snmp(ip, oid, nxt=False, t=1.0):
    pdu = _tlv(0xa1 if nxt else 0xa0, _bint(int(time.time()) & 0x7fff) + _bint(0) + _bint(0) + _tlv(0x30, _tlv(0x30, _boid(oid) + b"\x05\x00")))
    msg = _tlv(0x30, _bint(1) + _tlv(4, b"public") + pdu)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(t)
    try:
        s.sendto(msg, (ip, 161)); b = s.recv(65535)
    finally: s.close()
    (_, top), _ = _parse(b); pdu = top[2][1]
    if _val(*pdu[1]) != 0: return None, None
    o, v = pdu[3][1][0][1]
    return _oidstr(o[1]), _val(*v)


def snmp_walk(ip, base, limit=16):
    out, o = [], base
    for _ in range(limit):
        try: o, v = snmp(ip, o, True)
        except Exception: break
        if not o or not o.startswith(base + "."): break
        out.append((o, v))
    return out


def _snmp_info(ip):
    try: _, descr = snmp(ip, "1.3.6.1.2.1.1.1.0")
    except Exception: return {}
    if descr is None: return {}
    info = {"descr": str(descr)[:160]}
    try: info["name"] = snmp(ip, "1.3.6.1.2.1.1.5.0")[1]
    except Exception: pass
    try: info["uptime_s"] = int(snmp(ip, "1.3.6.1.2.1.1.3.0")[1]) // 100
    except Exception: pass
    info["temps"] = _snmp_temps(ip)
    return info


def _snmp_temps(ip):
    names = dict((o.rsplit(".", 1)[1], v) for o, v in snmp_walk(ip, "1.3.6.1.4.1.2021.13.16.2.1.2"))      # LM-SENSORS
    vals = snmp_walk(ip, "1.3.6.1.4.1.2021.13.16.2.1.3")
    t = [{"n": str(names.get(o.rsplit(".", 1)[1], "sensor")), "c": round(v / 1000, 1)} for o, v in vals if isinstance(v, int) and 0 < v < 150000]
    if not t:                                                                                         # ENTITY-SENSOR: type 8 = celsius
        types = dict((o.rsplit(".", 1)[1], v) for o, v in snmp_walk(ip, "1.3.6.1.2.1.99.1.1.1.1", 40))
        for o, v in snmp_walk(ip, "1.3.6.1.2.1.99.1.1.1.4", 40):
            i = o.rsplit(".", 1)[1]
            if types.get(i) == 8 and isinstance(v, int) and 0 < v < 150: t.append({"n": "sensor " + i, "c": v})
    return t[:12]


def _netbios(ip):
    q = struct.pack(">HHHHHH", 0x4a52, 0, 1, 0, 0, 0) + b"\x20" + b"CK" + b"A" * 30 + b"\x00" + struct.pack(">HH", 0x21, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(1.0)
    try:
        s.sendto(q, (ip, 137)); b = s.recv(2048)
        n = b[56]
        for k in range(n):
            e = b[57 + 18 * k: 57 + 18 * (k + 1)]
            if e[15] == 0 and not (e[16] & 0x80): return e[:15].decode("ascii", "replace").strip()
    except Exception: return None
    finally: s.close()


def _ssdp():
    """UPnP description URLs found by the lanscan helper (multicast needs the host network)."""
    try:
        j = json.load(open(os.path.join(LANDIR, "ssdp.json")))
        return j.get("loc", {}) if time.time() - j.get("at", 0) < 3600 else {}
    except Exception: return {}


def _upnp(ip):
    u = _ssdp().get(ip)
    if not u: return {}
    try:
        x = _http(u, 3, 131072)[2]
        g = lambda tag: (re.search(r"<%s>(.*?)</%s>" % (tag, tag), x, re.S) or [None, None])[1]
        return {k: v.strip()[:80] for k, v in {"name": g("friendlyName"), "maker": g("manufacturer"), "model": g("modelName"),
                                               "model_no": g("modelNumber"), "about": g("modelDescription")}.items() if v}
    except Exception: return {}


def guess(rec):
    p, v = rec.get("probe", {}), (rec.get("vendor") or "").lower()
    ports, n = set(p.get("ports", [])), " ".join(str(x) for x in [rec.get("name"), rec.get("dns"), (p.get("upnp") or {}).get("model"),
                                                                    (p.get("cast") or {}).get("model"), (p.get("snmp") or {}).get("descr"), p.get("netbios")]).lower()
    titles = " ".join(str(w.get("title", "")) + " " + str(w.get("server", "")) for w in (p.get("web") or {}).values()).lower()
    n += " " + titles
    if re.search(r"pfsense|opnsense|openwrt|router|firewall|gateway", titles): return "Router / firewall"
    if "asus" in v and "httpd" in titles: return "ASUS router / mesh Wi-Fi node"
    if re.search(r"home hub|hue bridge|homebridge|home assistant|smartthings", titles): return "Smart-home hub"
    if p.get("cast") or 8009 in ports: return "Google Cast / Nest device"
    if p.get("samsung") or "samsung" in v and 8001 in ports: return "Samsung smart TV"
    if ports & {515, 631, 9100} or "printer" in n: return "Printer"
    if 554 in ports or "camera" in n: return "Camera"
    if 62078 in ports: return "iPhone / iPad"
    if 3389 in ports or 445 in ports and 139 in ports: return "Windows computer"
    if 548 in ports or "apple" in v: return "Apple device"
    if 1883 in ports or re.search(r"espressif|tuya|shelly|ge lighting|signify|philips lighting|lifx", v + n): return "Smart-home device"
    if "private" in v: return "Phone / tablet / watch (private address)"
    if re.search(r"mikrotik|ubiquiti|tp-link|netgear|cisco|aruba|routerboard|unifi", v + n): return "Network equipment"
    if 8006 in ports: return "Proxmox server"
    if 22 in ports: return "Linux / network device"
    if p.get("web"): return "Device with a web page"
    return "Unknown device"


def probe(key):
    with LOCK: rec = REG["devices"].get(key)
    if not rec or not rec.get("ip"): return
    ip = rec["ip"]
    with ThreadPoolExecutor(16) as ex: ok = [p for p, o in zip(PORTS, ex.map(lambda p: _port(ip, p), PORTS)) if o]
    pr = {"ports": ok, "services": [PORTS[p] for p in ok], "at": int(time.time())}
    w = _web(ip, ok)
    if w: pr["web"] = w
    if 8008 in ok or 8009 in ok:
        c = _cast(ip)
        if c: pr["cast"] = c
    if 8001 in ok:
        s = _samsung(ip)
        if s: pr["samsung"] = s
    u = _upnp(ip)
    if u: pr["upnp"] = u
    sn = _snmp_info(ip)
    if sn: pr["snmp"] = sn
    nb = _netbios(ip) if 139 in ok or 445 in ok else None
    if nb: pr["netbios"] = nb
    with LOCK:
        rec["probe"] = pr; rec["what"] = guess(rec)
        fw = (pr.get("cast") or {}).get("firmware") or (pr.get("samsung") or {}).get("firmware")
        if fw: rec["firmware"] = fw
    return rec


def dkey(f):
    """Devices are remembered by MAC address; without one (Docker Desktop can't see them) by IP address."""
    return f.get("mac") or ("ip:" + f["ip"] if f.get("ip") else None)


# ------------------------------------------------------------------ scan hook (hub calls this after every sweep)
_up_prev = {}


def known():
    try: return vault.read_json(KNOWN + ".enc", "known", None) or {}
    except Exception: return {}


def on_scan(devs):
    new = []
    now = int(time.time())
    kn = known()
    with LOCK:
        # the first sweeps after install learn what is already here (MAC addresses arrive a little later than IPs)
        REG.setdefault("baseline_at", now)
        base = REG["baseline"] and now - REG["baseline_at"] > 600
        for f in devs:
            k = dkey(f)
            if not k: continue
            r = REG["devices"].get(k)
            old = REG["devices"].get("ip:" + f["ip"]) if r is None and f.get("mac") and f.get("ip") else None
            if old is not None:                                  # known by its address before; now we know its MAC too
                r = REG["devices"][k] = REG["devices"].pop("ip:" + f["ip"])
                r["mac"] = f["mac"]; r["vendor"] = vendor(f["mac"]) or r.get("vendor")
            if r is None:
                r = REG["devices"][k] = {"mac": f.get("mac") or "", "first": now, "vendor": vendor(f.get("mac"))}
                if not base: r["seed"] = True                     # already here when the assistant started watching
                elif f.get("up"): new.append(k)
            if f.get("up"): r["last"] = now; r["ip"] = f.get("ip") or r.get("ip")
            r["name"] = kn.get(k) or f.get("name") or r.get("name") or ""; r["dns"] = f.get("dns") or r.get("dns")
            r["kind"] = f.get("kind"); r["up"] = bool(f.get("up")) or f.get("status") == "running"
            if f.get("kind") in ("lab", "vm", "host", "router"):    # your machines going away / coming back
                nm = re.sub(r"\s*\(.*$", "", r["name"]) or f.get("ip")
                prev = _up_prev.get(k); _up_prev[k] = r["up"]
                if prev is True and not r["up"]: event("warn", "%s went offline" % nm, "off:" + k)
                if prev is False and r["up"]: event("info", "%s is back online" % nm, "on:" + k)
        seen = {dkey(f) for f in devs}
        for k, r in REG["devices"].items():                     # not answering this sweep: gone (phones leave, PCs sleep)
            if k not in seen and r.get("up"):
                r["up"] = False; _up_prev[k] = False
                if r.get("kind") == "lab": event("warn", "%s went offline" % (re.sub(r"\s*\(.*$", "", r.get("name") or "") or r.get("ip")), "off:" + k)
        REG["baseline"] = True
    for k in new:
        r = REG["devices"][k]
        event("new", "NEW DEVICE joined the network: %s (%s%s) - identifying it..." % (r.get("ip"), r.get("vendor") or "unknown maker",
                                                                                       ", " + r["name"] if r.get("name") else ""), "new:" + k)
    def work():
        for k in new:
            try:
                r = probe(k)
                if r:
                    event("new", "Identified %s: %s%s%s" % (r.get("ip"), r.get("what"), (" · " + ", ".join(r["probe"]["services"][:5])) if r["probe"].get("services") else "",
                                                           " · firmware " + r["firmware"] if r.get("firmware") else ""), "id:" + k)
                    try:
                        import guardian; guardian.on_new_device(k, r)
                    except Exception: pass
            except Exception as e: event("info", "Could not identify %s: %s" % (k, str(e)[:80]))
        stale = [m for m, r in list(REG["devices"].items()) if r.get("up") and r.get("ip") and now - (r.get("probe") or {}).get("at", 0) > 6 * 3600]
        for m in stale[:8]:
            try: probe(m)
            except Exception: pass
        _save()
    threading.Thread(target=work, daemon=True, name="dev-probe").start()


# ------------------------------------------------------------------ alerts from the live readings
LIMITS = {"cpu_temp": (85, 95, "CPU"), "gpu_temp": (83, 90, "GPU"), "nvme_temp": (70, 80, "NVMe drive"), "hottest_disk": (50, 58, "hard drive")}


def label(node_name):
    return {T.SELF: name() + "'s server", T.ROUTER_NODE: "The router"}.get(node_name, node_name)


def watch_temps():
    while True:
        try:
            for nm, n in T.snapshot()["nodes"].items():
                l = n.get("live", {})
                for k, (warn, crit, what) in LIMITS.items():
                    v = l.get(k)
                    if isinstance(v, (int, float)) and v >= warn:
                        lvl = "crit" if v >= crit else "warn"
                        event(lvl, "%s %s at %d°C (limit %d°C)" % (label(nm), what, v, warn), "temp:%s:%s:%s" % (nm, k, lvl), 1800)
        except Exception: pass
        time.sleep(30)


def snmp_live():
    """Devices that share temperatures over SNMP: refresh them every minute."""
    while True:
        time.sleep(60)
        for k, r in list(REG["devices"].items()):
            sn = (r.get("probe") or {}).get("snmp")
            if sn and sn.get("temps") and r.get("up"):
                try: sn["temps"] = _snmp_temps(r["ip"]); sn["temps_at"] = int(time.time())
                except Exception: pass


# ------------------------------------------------------------------ firmware + updates (every 6 h)
FW_PVE = r"""pveversion; echo @@; apt list --upgradable 2>/dev/null | grep upgradable | cut -d/ -f1; echo @@
cat /sys/class/dmi/id/board_name /sys/class/dmi/id/bios_version /sys/class/dmi/id/bios_date 2>/dev/null; echo @@
for i in $(ls /sys/class/net); do case $i in veth*|tap*|fw*|vmbr*|lo|bond*) continue;; esac; ethtool -i $i 2>/dev/null | awk -v n=$i '/^driver/{d=$2}/^firmware-version/{$1="";f=$0}END{print n"|"d"|"f}'; done; echo @@
lsblk -d -n -o NAME,MODEL,REV | grep -v '^zd'; echo @@; uname -r"""


def fw_proxmox():
    p = [x.strip() for x in T.ssh(T.PVE, FW_PVE, 120).split("@@")]
    upd = [x for x in p[1].splitlines() if x]
    b = p[2].splitlines()
    items = [["Proxmox", p[0].split(" (")[0].replace("pve-manager/", "VE ")], ["Kernel", p[5] if len(p) > 5 else ""],
             ["BIOS" + (" (%s)" % b[0] if b else ""), " · ".join(b[1:])]]
    for ln in p[3].splitlines():
        n, d, f = (ln.split("|") + ["", ""])[:3]
        if f.strip() and f.strip() != "N/A": items.append(["Network card %s (%s)" % (n, d), f.strip()])
    for ln in p[4].splitlines():
        q = ln.split()
        if len(q) >= 2: items.append(["Disk %s %s" % (q[0], " ".join(q[1:-1])), "firmware " + q[-1]])
    T.put_inv(T.pve_name(), {"fw": {"items": [i for i in items if i[1]], "updates": {"count": len(upd), "names": upd[:40], "checked": int(time.time()),
                                    "how": "Proxmox packages (apt). Install them from Proxmox > Updates, or ask %s." % name()}}})
    if len(upd) >= 30: event("info", "%s has %d Proxmox updates waiting" % (T.pve_name(), len(upd)), "upd:pve", 86400)


def fw_self():
    sh = lambda c: subprocess.run(c, shell=True, capture_output=True, text=True, timeout=60).stdout.strip()
    import brain
    g = sh("nvidia-smi --query-gpu=name,driver_version --format=csv,noheader 2>/dev/null").split(", ")
    owui = ""
    try:
        with urllib.request.urlopen(os.environ.get("JARVIS_OWUI_URL", "http://openwebui:8080") + "/api/version", timeout=5) as r:
            owui = json.loads(r.read()).get("version", "")
    except Exception: pass
    items = [["Build Your Own Jarvis", brain.VERSION], ["Host kernel", sh("uname -r")],
             ["Claude Code", sh("claude --version 2>/dev/null").replace(" (Claude Code)", "")], ["Open WebUI", owui],
             [(g[0] + " driver") if len(g) > 1 else "GPU driver", g[1] if len(g) > 1 else ""]]
    T.put_inv(T.SELF, {"fw": {"items": [i for i in items if i[1]], "updates": {"count": None, "names": [], "checked": int(time.time()),
                              "how": "Run ./jarvisctl update on the server to get the newest version of everything."}}})


def fw_router():
    out = T.ssh(T.ROUTER, "if [ -d /etc/inc ]; then echo pfSense $(cat /etc/version); uname -r; timeout 90 pfSense-upgrade -c 2>&1 | tail -2; "
                          "else echo OPNsense $(opnsense-version -v 2>/dev/null); uname -r; echo 'Check in System > Firmware'; fi", 120).splitlines()
    up = " ".join(out[2:]).strip()
    ok = "up to date" in up.lower()
    T.put_inv(T.ROUTER_NODE, {"fw": {"items": [["Router OS", out[0] if out else "?"], ["FreeBSD kernel", out[1] if len(out) > 1 else ""]],
                                     "updates": {"count": 0 if ok else (1 if up and "Check in" not in up else None), "names": [] if ok else [up[:120]],
                                                 "checked": int(time.time()), "how": "Use the router's own update page. Updating restarts it."}}}, kind="router")


def fw_vms():
    out = T.ssh(T.PVE, "for v in $(qm list | awk 'NR>1 && $3==\"running\"{print $1}'); do echo \"##$v\"; timeout 6 qm agent $v get-osinfo 2>/dev/null; done", 90)
    names = {n.get("vmid"): k for k, n in T.snapshot()["nodes"].items() if n.get("vmid")}
    for blk in out.split("##")[1:]:
        vmid, _, js = blk.partition("\n")
        try: j = json.loads(js)
        except Exception: continue
        nm = names.get(vmid.strip())
        if nm:
            T.put_inv(nm, {"fw": {"items": [["OS (seen by Proxmox)", j.get("pretty-name", "")], ["Kernel / build", j.get("kernel-release", "")]]}})


WIN_FW = r"""$ErrorActionPreference='SilentlyContinue'
$os=Get-CimInstance Win32_OperatingSystem; $bi=Get-CimInstance Win32_BIOS; $cv=Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
$u=$null; $last=$null
try { $se=New-Object -ComObject Microsoft.Update.Session; $s=$se.CreateUpdateSearcher(); $s.Online=$false; $r=$s.Search("IsInstalled=0 and IsHidden=0"); $u=@($r.Updates | ForEach-Object { $_.Title }) } catch {}
try { $last=(New-Object -ComObject Microsoft.Update.AutoUpdate).Results.LastSearchSuccessDate.ToString('yyyy-MM-dd HH:mm') } catch {}
[ordered]@{os="$($os.Caption) $($cv.DisplayVersion) (build $($os.BuildNumber).$($cv.UBR))"; bios="$($bi.SMBIOSBIOSVersion)"; bios_date=$(if ($bi.ReleaseDate) { $bi.ReleaseDate.ToString('yyyy-MM-dd') } else { '' });
 gpu=@(Get-CimInstance Win32_VideoController | ForEach-Object { "$($_.Name)|$($_.DriverVersion)" }); disks=@(Get-CimInstance Win32_DiskDrive | ForEach-Object { "$($_.Model)|$($_.FirmwareRevision)" });
 updates=$u; last_search=$last } | ConvertTo-Json -Compress -Depth 3"""

MAC_FW = r"""python3 - <<'EOF'
import json, subprocess
sh = lambda c, t=150: subprocess.run(c, shell=True, capture_output=True, text=True, timeout=t).stdout
lst = sh("softwareupdate -l 2>&1")
ups = [l.split("Label:")[1].strip() for l in lst.splitlines() if "Label:" in l]
hw = json.loads(sh("system_profiler -json SPHardwareDataType", 60) or "{}").get("SPHardwareDataType", [{}])[0]
print(json.dumps({"os": sh("sw_vers -productName").strip() + " " + sh("sw_vers -productVersion").strip() + " (" + sh("sw_vers -buildVersion").strip() + ")",
                  "boot": hw.get("boot_rom_version"), "updates": ups}))
EOF"""


def fw_agents():
    d = HUB.load()
    for nm, m in d["machines"].items():
        if not HUB.online(nm) or HUB.st(nm)["info"].get("paused"): continue
        try:
            if m.get("os") == "windows":
                j = T.agent_shell(HUB, d, nm, WIN_FW, 180)
                items = [["Windows", j.get("os")], ["BIOS", " · ".join(x for x in [j.get("bios"), j.get("bios_date")] if x)]]
                items += [[g.split("|")[0] + " driver", g.split("|")[1]] for g in j.get("gpu") or [] if "|" in g]
                items += [["Disk " + x.split("|")[0], "firmware " + x.split("|")[1]] for x in j.get("disks") or [] if "|" in x and x.split("|")[1]]
                ups = j.get("updates")
                T.put_inv(nm, {"fw": {"items": [i for i in items if i[1]], "updates": {"count": None if ups is None else len(ups), "names": (ups or [])[:30],
                               "checked": int(time.time()), "how": "Windows Update (last check by Windows: %s). Installing usually needs a restart." % (j.get("last_search") or "unknown")}}})
            elif m.get("os") == "linux":
                j = T.agent_shell(HUB, d, nm, T.LINUX_PY.replace("MODE", "fw"), 400)
                ups = j.get("updates")
                T.put_inv(nm, {"fw": {"items": j.get("items") or [], "updates": {"count": None if ups is None else len(ups), "names": (ups or [])[:30],
                                      "checked": int(time.time()), "how": j.get("how") or "Use the system's package manager."}}})
            elif m.get("os") == "macos":
                j = T.agent_shell(HUB, d, nm, MAC_FW, 200)
                T.put_inv(nm, {"fw": {"items": [i for i in [["macOS", j.get("os")], ["Boot ROM", j.get("boot")]] if i[1]],
                                      "updates": {"count": len(j.get("updates") or []), "names": j.get("updates") or [], "checked": int(time.time()),
                                                  "how": "System Settings > General > Software Update."}}})
        except Exception as e: T.err("firmware:" + nm, e)


# ------------------------------------------------------------------ power
A = {"start": ("POWER ON", "low"), "shutdown": ("SHUT DOWN", "high"), "reboot": ("RESTART", "high"), "stop": ("FORCE OFF", "high"),
     "lock": ("LOCK SCREEN", "low"), "sleep": ("SLEEP", "mid"), "cancel": ("CANCEL SHUTDOWN", "low"), "wake": ("WAKE ON LAN", "low")}
STOP_WARN = "Like pulling the plug: unsaved data can be lost. Use SHUT DOWN unless it is frozen."


def warn_for(key, nm, how):
    if how == "Proxmox host":
        return ("Every VM on %s stops (Proxmox shuts them down cleanly first)%s. RESTART takes a few minutes; after SHUT DOWN someone has "
                "to press its power button." % (nm, ", including %s if it runs there" % name() if os.environ.get("JARVIS_ON_PVE") else ""))
    if how.startswith("router"):
        return "Internet and routing drop for the whole network for a few minutes, including Tailscale."
    return "Unsaved work on %s can be lost, and anyone using it is disconnected." % nm


def controls():
    """{key: {"name", "how", "actions": [{"a", "label", "level", "warn"}]}}; key = lower-case name, or mac:<mac>."""
    out = {}

    def add(key, nm, how, acts):
        e = out.setdefault(key, {"name": nm, "how": how, "actions": []})
        for a in acts:
            if any(x["a"] == a for x in e["actions"]): continue
            lab, lvl = A[a]
            w = STOP_WARN if a == "stop" else warn_for(key, nm, how) if lvl == "high" else ""
            e["actions"].append({"a": a, "label": lab, "level": lvl, "warn": w, "how": how})
    try:
        nodes = T.snapshot()["nodes"]
        for f in HUB.FOUND["devices"]:
            nm = re.sub(r"\s*\(.*$", "", f.get("name") or "").strip()
            if f.get("kind") == "vm" and f.get("vmid") and T.PVE:
                live = (nodes.get(nm) or {}).get("live", {})
                run = live.get("running", f.get("up"))
                add(nm.lower(), nm, "Proxmox VM %s" % f["vmid"], ["shutdown", "reboot", "stop"] if run else ["start"])
            elif f.get("kind") == "host" and T.PVE: add("host:pve", T.pve_name(), "Proxmox host", ["reboot", "shutdown"])
            elif f.get("kind") == "router" and T.ROUTER: add("router", "Router", "router (SSH)", ["reboot"])
            elif f.get("mac") and not f.get("up") and not f.get("enrolled"): add("mac:" + f["mac"], nm or f["mac"], "Wake-on-LAN packet", ["wake"])
        d = HUB.load()
        vmnames = {k.lower() for k, v in out.items() if v["how"].startswith("Proxmox VM")}
        for nm, m in d["machines"].items():
            k = nm.lower()
            if HUB.online(nm):
                add(k, nm, "Hands", ["lock"] if k in vmnames else ["reboot", "shutdown", "sleep", "lock", "cancel"] if m.get("os") == "windows" else ["reboot", "shutdown", "sleep", "lock"])
            elif k not in vmnames:
                mac = next((x.get("mac") for x in HUB.FOUND["devices"] if (x.get("enrolled") or "").lower() == k and x.get("mac")), None)
                if mac: add(k, nm, "Wake-on-LAN packet", ["wake"])
        for k, r in REG["devices"].items():                         # remembered computers that are off now
            if r.get("mac") and not r.get("up") and r.get("kind") in ("lab", "device") and "mac:" + r["mac"] not in out and (r.get("what") or "").startswith(("Windows", "Linux", "Apple")):
                add("mac:" + r["mac"], re.sub(r"\s*\(.*$", "", r.get("name") or "") or r["mac"], "Wake-on-LAN packet", ["wake"])
    except Exception as e: T.err("controls", e)
    return out


def wake(mac):
    """The magic packet must go out on the home network: the lanscan helper (host network) sends it. Without the helper
    (Docker Desktop) it is sent from here, which only works when this container can broadcast to your network."""
    os.makedirs(os.path.join(LANDIR, "wake"), exist_ok=True)
    if os.path.exists(os.path.join(LANDIR, "neigh.json")) and time.time() - os.path.getmtime(os.path.join(LANDIR, "neigh.json")) < 600:
        with open(os.path.join(LANDIR, "wake", "%d-%s.json" % (time.time() * 1000, mac.replace(":", ""))), "w") as f: json.dump({"mac": mac}, f)
        return
    pkt = b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    dst = [("255.255.255.255", 9)]
    if LAN: dst.append((str(ipaddress.ip_network(LAN, strict=False).broadcast_address), 9))
    for d in dst:
        try: s.sendto(pkt, d)
        except Exception: pass
    s.close()


WIN_PWR = {"reboot": 'shutdown /r /t 30 /c "Restart requested from the network map"', "shutdown": 'shutdown /s /t 30 /c "Shutdown requested from the network map"',
           "sleep": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0", "lock": "rundll32.exe user32.dll,LockWorkStation", "cancel": "shutdown /a"}
MAC_PWR = {"reboot": "osascript -e 'tell application \"System Events\" to restart'", "shutdown": "osascript -e 'tell application \"System Events\" to shut down'",
           "sleep": "pmset sleepnow", "lock": "pmset displaysleepnow"}

_LIN_T = r"""q=$(command -v qdbus6 || command -v qdbus || true)
can=$(busctl call org.freedesktop.login1 /org/freedesktop/login1 org.freedesktop.login1.Manager {can} 2>/dev/null | cut -d'"' -f2)
if [ "$can" = yes ]; then setsid -f sh -c 'sleep 5; systemctl {sc}' >/dev/null 2>&1 </dev/null; echo "{verb} in 5 s (systemd)"
elif [ -n "$q" ] && $q {kde} >/dev/null 2>&1; then echo "{verb} (through the KDE session)"
elif command -v gnome-session-quit >/dev/null && [ "{sc}" != suspend ]; then setsid -f gnome-session-quit --{gn} --force >/dev/null 2>&1 </dev/null; echo "{verb} (through the GNOME session)"
else echo "This computer wants a password before it will {word} (polkit says: ${{can:-unknown}}). Do it on the computer itself."; exit 1; fi"""
LIN_PWR = {
    "reboot": _LIN_T.format(can="CanReboot", sc="reboot", verb="Restarting", word="restart", gn="reboot", kde="org.kde.Shutdown /Shutdown logoutAndReboot"),
    "shutdown": _LIN_T.format(can="CanPowerOff", sc="poweroff", verb="Shutting down", word="shut down", gn="power-off", kde="org.kde.Shutdown /Shutdown logoutAndShutdown"),
    "sleep": _LIN_T.format(can="CanSuspend", sc="suspend", verb="Going to sleep", word="sleep", gn="x",
                           kde="org.kde.Solid.PowerManagement /org/kde/Solid/PowerManagement/Actions/SuspendSession suspendToRam"),
    "lock": r"""ok=; for s in $(loginctl list-sessions --no-legend 2>/dev/null | awk -v u="$USER" '$3==u{print $1}'); do loginctl lock-session "$s" 2>/dev/null && ok=1; done
if [ -n "$ok" ]; then echo locked; exit 0; fi
q=$(command -v qdbus6 || command -v qdbus || true)
if [ -n "$q" ] && $q org.freedesktop.ScreenSaver /ScreenSaver Lock >/dev/null 2>&1; then echo locked; exit 0; fi
xdg-screensaver lock && echo locked""",
}


def power(key, action, confirm, who="owner"):
    c = controls().get(str(key).lower())
    if not c: return {"ok": False, "message": "No power control for that one."}
    act = next((x for x in c["actions"] if x["a"] == action), None)
    if not act: return {"ok": False, "message": "%s can't do %s right now." % (c["name"], action)}
    if act["level"] == "high" and str(confirm).strip().lower() != c["name"].lower():
        return {"ok": False, "message": "Type %s to confirm." % c["name"]}
    nm, how = c["name"], act["how"]
    try:
        if how.startswith("Proxmox VM"):
            vmid = how.split()[-1]
            if not vmid.isdigit(): raise RuntimeError("bad VM id")
            cmd = {"start": "qm start %s", "shutdown": "qm shutdown %s --timeout 300", "reboot": "qm reboot %s --timeout 300", "stop": "qm stop %s"}[action] % vmid
            T.ssh(T.PVE, "setsid nohup %s >/dev/null 2>&1 </dev/null &" % cmd, 20)
        elif how == "Proxmox host":
            T.ssh(T.PVE, "setsid nohup sh -c 'sleep 5; pvesh create /nodes/$(hostname)/status --command %s' >/dev/null 2>&1 </dev/null &"
                  % {"reboot": "reboot", "shutdown": "shutdown"}[action], 20)
        elif how.startswith("router"):
            T.ssh(T.ROUTER, "nohup sh -c 'sleep 3; if [ -x /etc/rc.reboot ]; then /etc/rc.reboot; else configctl system reboot; fi' >/dev/null 2>&1 </dev/null &", 20)
        elif how == "Hands":
            d = HUB.load(); m = d["machines"][nm]
            cmd = {"windows": WIN_PWR, "linux": LIN_PWR}.get(m.get("os"), MAC_PWR)[action]
            r = HUB.call(d, "run_shell", {"machine": nm, "command": cmd, "timeout": 20})
            if r.get("isError"): raise RuntimeError(r["content"][0]["text"][:150])
        elif how.startswith("Wake"):
            mac = key[4:] if key.startswith("mac:") else next((x.get("mac") for x in HUB.FOUND["devices"] if (x.get("enrolled") or "").lower() == key), None)
            if not mac or not re.fullmatch(r"[0-9a-f:]{17}", mac): raise RuntimeError("no MAC address known for it")
            wake(mac)
    except Exception as e:
        event("warn", "%s %s failed: %s" % (act["label"], nm, str(e)[:100]))
        return {"ok": False, "message": "Failed: %s" % str(e)[:150]}
    event("action", "%s: %s (by %s, via %s)" % (act["label"], nm, who, how))
    msg = {"wake": "Wake packet sent to %s. If it supports Wake-on-LAN it starts in a minute.",
           "cancel": "Pending shutdown on %s cancelled."}.get(action, "%s: " + act["label"].lower() + " sent.")
    return {"ok": True, "message": msg % nm}


def set_name(key, lbl):
    lbl = re.sub(r"[^\w .'()&+-]", "", str(lbl))[:40].strip()
    key = str(key).lower()
    if not (re.fullmatch(r"[0-9a-f:]{17}", key) or re.fullmatch(r"ip:[0-9.]{7,15}", key)): return {"ok": False, "message": "bad address"}
    k = known()
    if lbl: k[key] = lbl
    else: k.pop(key, None)
    vault.write_json(KNOWN + ".enc", "known", k)
    with LOCK:
        if key in REG["devices"]: REG["devices"][key]["name"] = lbl or REG["devices"][key].get("dns") or ""
    _save(); event("info", "Named %s: %s" % (key, lbl or "(name removed)"))
    return {"ok": True, "message": "Saved. It shows as %s after the next scan." % (lbl or "unnamed")}


def reprobe(key):
    key = str(key).lower()
    if key not in REG["devices"]: return {"ok": False, "message": "unknown device"}
    def go():
        r = probe(key); _save()
        if r: event("info", "Re-scanned %s: %s" % (r.get("ip"), r.get("what")), "rp:" + key, 5)
    threading.Thread(target=go, daemon=True).start()
    return {"ok": True, "message": "Scanning it now (about 10 s)."}


def public():
    with LOCK:
        return {"devices": json.loads(json.dumps(REG["devices"])), "events": EVENTS[-60:]}


def start(hub):
    global HUB
    HUB = hub; _load()
    threading.Thread(target=watch_temps, daemon=True, name="dev-temps").start()
    threading.Thread(target=snmp_live, daemon=True, name="dev-snmp").start()

    def first():                                   # identify everything already on the network once, quietly
        time.sleep(30)
        for k, r in list(REG["devices"].items()):
            if r.get("up") and r.get("ip") and not r.get("probe"):
                try: probe(k)
                except Exception: pass
        _save()
    threading.Thread(target=first, daemon=True, name="dev-first").start()
    jobs = [("firmware-self", fw_self, 60), ("firmware-computers", fw_agents, 150)]
    if T.PVE: jobs += [("firmware-proxmox", fw_proxmox, 70), ("firmware-vms", fw_vms, 130)]
    if T.ROUTER: jobs += [("firmware-router", fw_router, 90)]
    for src, fn, first_s in jobs:
        T._every(src, fn, 6 * 3600, first_s)
