"""Kage (影, "shadow"): your assistant's guardian, a ninja who watches the gate. The assistant is the keeper.

Every install gets its own ninja with a generated name (the owner can rename him). What he watches, all read-only:
  * the front door: every request that reaches your assistant through its proxy (Caddy sends him its access log).
    Requests from the public internet mean the assistant is reachable from outside; scanners and login hammering
    are reported.
  * strangers: a device joining your network for the first time (from the network map).
  * the threat scroll: once a day, CISA's list of flaws attackers are using right now, kept to software like yours.
  * the router, when you connect one (JARVIS_ROUTER=admin@<ip>, pfSense or OPNsense): its WAN firewall log,
    pfBlockerNG lists and Suricata alerts, if those are installed.
What he may change: NOTHING by default. Only when the owner turns on auto-block (in his scroll) and the router is
pfSense does he add a PUBLIC internet address to pfSense's own "EasyRule" WAN block list for 24 hours, after a port
scan, login hammering or a serious intrusion alert. Never private, CGNAT/Tailscale or DNS-resolver addresses, at most
40 a day, every block can be undone from the map, and he never attacks back.
"""
import ipaddress, json, os, random, re, socket, threading, time, urllib.request

import vault
import telemetry as T

DB = os.path.join(vault.DATA, "guardian.enc")
EVERY, BLOCK_H, MAX_DAY = 30, 24, 40
LOG_PORT = int(os.environ.get("KAGE_LOG_PORT", "5140"))
LOCK = threading.RLock()
HUB = None
NEVER = [ipaddress.ip_network(n) for n in ("0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
         "192.168.0.0/16", "224.0.0.0/3", "::/8", "fc00::/7", "fe80::/10", "ff00::/8")]
SAFE = {"1.1.1.1", "1.0.0.1", "8.8.8.8", "8.8.4.4", "9.9.9.9", "149.112.112.112", "208.67.222.222", "208.67.220.220"}
WATCH_BASE = ("microsoft windows apple macos linux ubuntu debian proxmox netgate pfsense opnsense ubiquiti unifi openssh chrome chromium "
              "firefox mozilla nvidia docker openssl sudo glibc samba tailscale caddy python synology qnap truenas tp-link netgear asus "
              "router plex").split()
RISKY_PORTS = {22: "SSH", 23: "Telnet", 445: "Windows file sharing", 3389: "Remote Desktop", 5900: "VNC", 8006: "Proxmox",
               80: "web", 443: "web", 8080: "web", 1433: "SQL Server", 3306: "MySQL", 5432: "PostgreSQL", 6379: "Redis"}
PROBE_PATHS = re.compile(r"wp-login|wp-admin|xmlrpc|\.env|\.git/|phpmyadmin|/cgi-bin/|/boaform|/HNAP1|/actuator|/vendor/phpunit|\.php\b|/shell|/console", re.I)
S = {"name": "", "autoblock": os.environ.get("KAGE_AUTOBLOCK", "off").lower() in ("on", "1", "yes", "true"),
     "off": {}, "incidents": [], "blocks": {}, "allow": [], "stats": {}, "intel": {"at": 0, "items": [], "seen": [], "feeds": {}},
     "wan": {}, "suricata": {}, "seq": 0, "started": 0, "last_cycle": 0, "error": "", "door_public_seen": 0}
_hits = {}          # public ip -> {"ports": set, "n": int, "first": t, "last": t, "risky": {}}  (WAN knocks, last 15 min)
_door = {}          # public ip -> {"n": int, "bad": int, "probe": int, "first": t, "last": t, "paths": set}
_cool = {}

# ------------------------------------------------------------------ his name
_A = ["Kage", "Kaze", "Tsuki", "Yoru", "Kiri", "Hoshi", "Ame", "Yuki", "Kumo", "Mizu", "Sora", "Kuro", "Shiro", "Rai", "Tora",
      "Taka", "Ishi", "Mori", "Kawa", "Nagi", "Hisa", "Sumi", "Tetsu", "Ari", "Asa", "Fuyu", "Haru", "Ka", "Shin", "Ren"]
_B = ["maru", "zan", "jin", "ga", "ki", "to", "suke", "mon", "ya", "tsune", "nori", "ichi", "kaze", "hiko", "zo", "bachi", "ro", "nosuke"]
_TAKEN = {"kirimaru", "kagemaru", "shikamaru", "hanzo", "ryu", "kakashi", "sasuke", "naruto", "itachi", "jiraiya", "raiden", "hayabusa"}


def new_name():
    """A ninja name of his own, different on every install (two syllable groups, ~540 combinations)."""
    r = random.SystemRandom()
    while True:
        a, b = r.choice(_A), r.choice(_B)
        n = a + b
        if n.lower() not in _TAKEN and not a.lower().endswith(b[:2]): return n


def clean_name(n):
    n = re.sub(r"[^\w '\-]", "", str(n or ""), flags=re.U).strip()[:24]
    return n


def ninja():
    return S.get("name") or "Kage"


def keeper():
    try:
        import brain
        return brain.config().get("name") or "Jarvis"
    except Exception: return "Jarvis"


def _now(): return time.time()


def load():
    global S
    try:
        d = vault.read_json(DB, "guardian", None) or {}
        for k, v in S.items(): d.setdefault(k, v)
        S = d
    except Exception: pass
    if not S.get("name"):
        S["name"] = clean_name(os.environ.get("KAGE_NAME", "")) or new_name()


def save():
    with LOCK:
        vault.write_json(DB, "guardian", S)


def public(ip):
    try: a = ipaddress.ip_address(ip)
    except ValueError: return False
    return not any(a in n for n in NEVER if n.version == a.version) and ip not in SAFE


def who(ip):
    """Name of a device from the hub's last scan."""
    try:
        for d in HUB.FOUND["devices"]:
            if d.get("ip") == ip: return (d.get("name") or d.get("dns") or ip).split(" (")[0]
    except Exception: pass
    return ip


def stat(k, n=1):
    day = time.strftime("%F")
    st = S["stats"]
    if st.get("day") != day: S["stats"] = st = {"day": day}
    st[k] = st.get(k, 0) + n


def report(kind, anim, level, title, text, say, ip=None, cool_key=None, cool=0, **extra):
    """An incident: shown in his scroll (with REPLAY), spoken in his voice, and sent to the assistant's event log."""
    if cool_key and cool and _now() - _cool.get(cool_key, 0) < cool: return None
    if cool_key: _cool[cool_key] = _now()
    with LOCK:
        S["seq"] += 1
        inc = dict(id=S["seq"], t=int(_now()), kind=kind, anim=anim, level=level, title=title, text=text, say=say, ip=ip, **extra)
        S["incidents"].append(inc); del S["incidents"][:-300]
    try:
        import devices
        devices.event({"crit": "crit", "warn": "warn", "action": "action"}.get(level, "info"), ninja().upper() + " · " + title + ": " + text, key="kage:%d" % inc["id"])
    except Exception: pass
    return inc


# ------------------------------------------------------------------ the router (optional)
def router_is_pfsense():
    return T.ROUTER and "pfsense" in (T.node(T.ROUTER_NODE)["inv"].get("os") or S["wan"].get("os", "")).lower()


def can_block():
    return bool(S.get("autoblock")) and router_is_pfsense()


def ssh(cmd, timeout=60):
    out = T.ssh(T.ROUTER, cmd, timeout)
    return out, 0


def block(ip, reason, by=None):
    by = by or ninja()
    if not public(ip): return False, "%s is a private, CGNAT/Tailscale or trusted address; %s never blocks those." % (ip, ninja())
    if ip in S["allow"]: return False, "%s is on the owner's allow list." % ip
    if ip in S["blocks"]: return True, "%s is already blocked." % ip
    if not router_is_pfsense(): return False, "blocking needs a pfSense router connected (JARVIS_ROUTER); he reports instead"
    if by == ninja() and not S.get("autoblock"): return False, "auto-block is off, so he only reports (turn it on in his scroll)"
    if by == ninja() and S["stats"].get("blocks", 0) >= MAX_DAY: return False, "daily limit of %d automatic blocks reached" % MAX_DAY
    out, rc = ssh("/usr/local/bin/easyrule block wan %s" % ip, 60)
    if "uccess" not in out and "already" not in out.lower():
        return False, "pfSense refused: " + (out.strip()[-160:] or "no answer")
    with LOCK:
        S["blocks"][ip] = {"at": int(_now()), "until": int(_now() + BLOCK_H * 3600), "reason": reason, "by": by}
        stat("blocks"); save()
    HUB and HUB.log("KAGE blocked %s for %dh: %s (%s)" % (ip, BLOCK_H, reason, by))
    return True, "blocked %s for %d hours" % (ip, BLOCK_H)


def unblock(ip, by="owner"):
    try: out, _ = ssh("/usr/local/bin/easyrule unblock wan %s" % ip, 60)
    except Exception as e: out = str(e)
    with LOCK:
        S["blocks"].pop(ip, None); save()
    HUB and HUB.log("KAGE unblocked %s (%s): %s" % (ip, by, out.strip()[-120:]))
    return True, "unblocked %s" % ip


def expire():
    for ip, b in list(S["blocks"].items()):
        if b.get("until", 0) < _now():
            unblock(ip, "24 h are up")
            report("release", "bow", "info", "Gate reopened", "The 24-hour block on %s ended." % ip,
                   "The day has passed. I have lifted the block on the stranger.", ip=ip)


FILTER_LOGS = "/var/log/filter.log /var/log/filter/latest.log"
FILES = {"pfb": "/var/log/pfblockerng/ip_block.log", "dnsbl": "/var/log/pfblockerng/dnsbl.log"}


def read_new():
    """Only the part of each log that is new since last time (byte offsets, remembered in his state)."""
    files = dict(FILES)
    files["filter"] = "$(for f in %s; do [ -f $f ] && { echo $f; break; }; done)" % FILTER_LOGS
    parts = []
    for name, f in files.items():
        o = int(S["off"].get(name, -1))
        parts.append(f'f={f}; o={o}; s=$(stat -f %z "$f" 2>/dev/null || echo 0); [ $o -lt 0 ] && o=$s; [ $s -lt $o ] && o=0; '
                     f'echo "@@F {name} $s $o"; [ $s -gt $o ] && tail -c +$((o+1)) "$f" | head -c 1500000')
    cmd = "; echo; ".join(parts)
    cmd += '; echo; for f in $(ls /var/log/suricata/*/eve.json /var/log/suricata/eve.json 2>/dev/null); do echo "@@E $f $(stat -f %z $f)"; done'
    out, _ = ssh(cmd, 90)
    if "@@F" not in out: raise RuntimeError("the router did not answer")
    chunks, cur, eve_sizes = {}, None, {}
    for ln in out.split("\n"):
        if ln.startswith("@@F "):
            _, name, s, o = ln.split(); cur = name; chunks[name] = {"size": int(s), "off": int(o), "lines": []}; continue
        if ln.startswith("@@E "):
            _, path, s = ln.split(); eve_sizes[path] = int(s); cur = None; continue
        if cur and ln: chunks[cur]["lines"].append(ln)
    for name, c in chunks.items():               # keep only whole lines; next time continue right after the last one used
        got = sum(len(x.encode()) + 1 for x in c["lines"])
        S["off"][name] = c["size"] if c["size"] - c["off"] > 1500000 else min(c["size"], c["off"] + got)
    so, eve_lines, cmds = S["off"].get("eve", {}), [], []
    for path, s in eve_sizes.items():
        if not re.fullmatch(r"/var/log/suricata/[\w./-]+/?eve\.json|/var/log/suricata/eve\.json", path): continue
        o = so.get(path, s)
        if s < o: o = 0
        if s > o: cmds.append(f'tail -c +{o + 1} {path} | head -c 2000000 | grep \'"event_type":"alert"\'')
        so[path] = s
    S["off"]["eve"] = so
    if cmds:
        o2, _ = ssh("; ".join(cmds), 90)
        eve_lines = [x for x in o2.split("\n") if x.startswith("{")]
    S["suricata"] = {"instances": sorted(p.split("/")[-2] if p.count("/") > 4 else "suricata" for p in eve_sizes), "running": bool(eve_sizes)}
    return chunks, eve_lines


def on_filter(lines):
    t, wan_if = _now(), S["wan"].get("if") or ""
    for ln in lines:
        if not wan_if or "," + wan_if + "," not in ln or ",block,in," not in ln: continue
        p = ln.split("filterlog", 1)[-1].split(": ", 1)[-1].split(",")
        try:
            if p[8] == "4": src, proto, dport = p[18], p[16], (p[21] if p[16] in ("tcp", "udp") else "")
            else: src, proto, dport = p[15], p[12].lower(), (p[18] if p[12].lower() in ("tcp", "udp") else "")
        except IndexError: continue
        if not public(src): stat("private_noise"); continue
        stat("knocks")
        h = _hits.setdefault(src, {"ports": set(), "n": 0, "first": t, "last": t, "risky": {}})
        h["n"] += 1; h["last"] = t
        if dport.isdigit(): h["ports"].add(int(dport))
        if dport.isdigit() and int(dport) in RISKY_PORTS: h["risky"][int(dport)] = h["risky"].get(int(dport), 0) + 1
    for ip, h in list(_hits.items()):
        if t - h["last"] > 900: _hits.pop(ip); continue
        if ip in S["blocks"]: continue
        reason = None
        if len(h["ports"]) >= 8: reason, anim, what = "port scan", "shuriken", "tried %d different doors" % len(h["ports"])
        else:
            for port, n in h["risky"].items():
                if n >= 6: reason, anim, what = "attack on %s" % RISKY_PORTS[port], "slash", "hammered the %s door %d times" % (RISKY_PORTS[port], n)
        if reason:
            ok, msg = block(ip, reason)
            report("scan" if reason == "port scan" else "brute", anim, "action" if ok else "warn",
                   "Intruder " + ("blocked" if ok else "spotted"), "%s %s at the router. %s" % (ip, what, msg[0].upper() + msg[1:]),
                   ("An intruder from %s %s. I have closed the gate on him for one day." % (_spoken_ip(ip), what)) if ok else
                   ("An intruder from %s %s. Your router turned him away. I am watching." % (_spoken_ip(ip), what)), ip=ip, blocked=ok,
                   cool_key=None if ok else "spot:" + ip, cool=0 if ok else 6 * 3600)
            _hits.pop(ip, None)


def _spoken_ip(ip): return "the address ending " + ip.split(".")[-1] if "." in ip else "a foreign address"


def on_pfb(lines):
    """pfBlockerNG: date,ts,iface,ifname,action,ipver,?,proto,src,dst,?,?,dir,geo,rule,range,feed,..."""
    outs = {}
    for ln in lines:
        p = ln.split(",")
        if len(p) < 17 or p[4] != "block": continue
        src, dst, d, feed = p[8], p[9], p[12], p[16]
        if d == "out": outs.setdefault((src, feed), set()).add(dst)
        else: stat("feed_blocks")
    for (src, feed), dsts in outs.items():
        nm = who(src)
        report("callout", "intercept", "warn", "Bad call intercepted",
               "%s (%s) tried to reach %s, an address on the %s threat list. pfBlockerNG stopped it. If that machine does it "
               "again, check it for malware." % (nm, src, ", ".join(sorted(dsts)[:3]), feed.replace("_v4", "")),
               "%s tried to speak with a known enemy. I caught the message before it left. Have that machine examined." % nm,
               ip=src, cool_key="pfb:" + src + feed, cool=6 * 3600)


def on_dnsbl(lines):
    bad = {}
    for ln in lines:
        p = ln.split(",")
        if len(p) < 9: continue
        group, dom, src = p[6], p[2], p[3]
        if re.search(r"ad|track|telemetry", group, re.I): stat("ads"); continue
        bad.setdefault((src, group), set()).add(dom)
    for (src, group), doms in bad.items():
        nm = who(src)
        report("dns", "intercept", "warn", "Poisoned name blocked",
               "%s (%s) looked up %s (on the %s list). pfBlockerNG answered with a dead end." % (nm, src, ", ".join(sorted(doms)[:3]), group),
               "%s asked the way to a dangerous place. I sent it nowhere." % nm, ip=src, cool_key="dns:" + src + group, cool=6 * 3600)


_sig = {}
def _count_sig(ip):
    t = _now(); L = [x for x in _sig.get(ip, []) if t - x < 3600] + [t]; _sig[ip] = L; return len(L)


def on_eve(lines):
    for ln in lines:
        try: e = json.loads(ln)
        except Exception: continue
        a = e.get("alert") or {}
        sev, sig, cat = int(a.get("severity", 3)), a.get("signature", "?"), a.get("category", "")
        src, dst = e.get("src_ip", ""), e.get("dest_ip", "")
        stat("ids_alerts")
        if public(src) and (sev == 1 or (sev == 2 and _count_sig(src) >= 3)):
            ok, msg = block(src, "Suricata: " + sig)
            report("ids", "slash", "action" if ok else "crit", "Intrusion " + ("cut down" if ok else "detected"),
                   "%s → %s: %s (%s, severity %d). %s" % (src, dst, sig, cat, sev, msg[0].upper() + msg[1:]),
                   "An attack from %s: %s. %s" % (_spoken_ip(src), cat or "a known pattern", "I have cut it down." if ok else "I am watching it closely."),
                   ip=src, blocked=ok)
        else:
            report("ids", "parry", "warn" if sev <= 2 else "info", "Suspicious traffic", "%s → %s: %s (%s, severity %d)" % (src, dst, sig, cat, sev),
                   "I saw something strange: %s. I am watching it." % (cat or "an odd pattern"), ip=src, cool_key="eve:" + sig, cool=3600)


def wan():
    """The router's internet side: which interface, its address, speed, gateway, traffic."""
    out, _ = ssh("w=$(route -n get default 2>/dev/null | awk '/interface:/{print $2}'); echo \"IF $w\"; ifconfig $w | grep -E 'media|inet '; "
                 "netstat -I $w -b -n | grep Link; route -n get default | awk '/gateway:/{print \"GW \"$2}'; "
                 "[ -d /etc/inc ] && echo OS pfSense || echo OS OPNsense; ls -1 /var/db/pfblockerng/deny/*.txt 2>/dev/null | wc -l; "
                 "stat -f '%m %N' /var/db/pfblockerng/deny/*.txt 2>/dev/null; pgrep -q suricata && echo SURI_RUNNING", 60)
    w, feeds = {"at": int(_now())}, {}
    for ln in out.split("\n"):
        ln = ln.strip()
        if ln.startswith("IF "): w["if"] = ln[3:].strip()
        if ln.startswith("GW "): w["gateway"] = ln[3:].strip()
        if ln.startswith("OS "): w["os"] = ln[3:].strip()
        m = re.search(r"media: .*\((\d+)(G?)base", ln)
        if m:
            v = int(m.group(1)) * (1000 if m.group(2) else 1)
            w["speed"] = "%g Gb" % (v / 1000) if v >= 1000 else "%d Mb" % v
        if ln.startswith("inet "): w["ip"] = ln.split()[1]
        if w.get("if") and ln.startswith(w["if"]) and "<Link" in ln:
            f = ln.split()
            try: w["bytes_in"], w["bytes_out"] = int(f[-5]), int(f[-2])
            except Exception: pass
        m2 = re.match(r"(\d+) /var/db/pfblockerng/deny/(\S+)\.txt", ln)
        if m2: feeds[m2.group(2).replace("_v4", "")] = int(m2.group(1))
        if ln == "SURI_RUNNING": w["suricata_running"] = True
    try: w["behind_nat"] = not public(w.get("ip", ""))
    except Exception: pass
    old = S.get("wan") or {}
    if old.get("bytes_in") and w.get("bytes_in") and w["at"] > old.get("at", 0):
        dt = w["at"] - old["at"]
        w["in_mbps"] = round((w["bytes_in"] - old["bytes_in"]) * 8 / dt / 1e6, 2)
        w["out_mbps"] = round((w["bytes_out"] - old["bytes_out"]) * 8 / dt / 1e6, 2)
    S["wan"] = w; S["intel"]["feeds"] = feeds


# ------------------------------------------------------------------ the front door (the proxy's access log)
def door_listener():
    """Caddy sends one JSON line per request here (log output net core:5140). Inside the Docker network only."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try: srv.bind(("0.0.0.0", LOG_PORT)); srv.listen(4)
    except Exception as e: HUB and HUB.log("KAGE front door listener not started: %s" % e); return

    def client(c):
        buf = b""
        with c:
            while True:
                try: b = c.recv(65536)
                except Exception: return
                if not b: return
                buf += b
                while b"\n" in buf:
                    ln, buf = buf.split(b"\n", 1)
                    try: on_door(json.loads(ln))
                    except Exception: pass
                if len(buf) > 1 << 20: buf = b""
    while True:
        c, a = srv.accept()
        if not public(a[0]) and not a[0].startswith("127."):
            threading.Thread(target=client, args=(c,), daemon=True).start()
        else: c.close()


def on_door(e):
    r = e.get("request") or {}
    ip = r.get("client_ip") or r.get("remote_ip") or ""
    if not public(ip): return
    t, st, uri = _now(), int(e.get("status") or 0), str(r.get("uri") or "")[:200]
    stat("door")
    with LOCK:
        d = _door.setdefault(ip, {"n": 0, "bad": 0, "probe": 0, "first": t, "last": t, "paths": set()})
        d["n"] += 1; d["last"] = t
        if st in (401, 403, 404, 405): d["bad"] += 1
        if PROBE_PATHS.search(uri): d["probe"] += 1; d["paths"].add(uri.split("?")[0][:60])
    if _now() - S.get("door_public_seen", 0) > 7 * 86400:
        S["door_public_seen"] = int(_now())
        report("door", "parry", "warn", "Your assistant is reachable from the internet",
               "%s reached %s's front door from the public internet. If you didn't open a port for it on purpose, close it on your router "
               "and use Tailscale instead: nothing outside your devices should see this page." % (ip, keeper()),
               "A stranger from outside stood at our front door. The gate is open to the world. Close it, and let only your own devices in.", ip=ip)


def door_check():
    t = _now()
    for ip, d in list(_door.items()):
        if t - d["last"] > 900: _door.pop(ip, None); continue
        if ip in S["blocks"] or d.get("done"): continue
        if d["probe"] >= 3 or d["bad"] >= 25:
            d["done"] = True
            what = ("looked for weak spots (%s)" % ", ".join(sorted(d["paths"])[:3])) if d["probe"] >= 3 else "was turned away %d times" % d["bad"]
            ok, msg = block(ip, "scanning the front door")
            report("door", "shuriken" if d["probe"] >= 3 else "slash", "action" if ok else "warn", "Prowler at the front door " + ("blocked" if ok else "spotted"),
                   "%s %s. %s" % (ip, what, msg[0].upper() + msg[1:]),
                   ("A prowler from %s %s. I have closed the gate on him for one day." if ok else "A prowler from %s %s. The door held. I am watching.") % (_spoken_ip(ip), what),
                   ip=ip, blocked=ok)


# ------------------------------------------------------------------ strangers on the network (called by devices.py)
def on_new_device(key, rec):
    what = rec.get("what") or "an unknown device"
    report("stranger", "intercept", "info" if re.search(r"phone|tablet|watch|private", what, re.I) else "warn", "A stranger entered",
           "%s joined your network: %s%s. If you don't recognise it, name it on the map or check your Wi-Fi password." %
           (rec.get("ip") or key, what, (" made by " + rec["vendor"]) if rec.get("vendor") and "Private" not in rec["vendor"] else ""),
           "Someone new has crossed the threshold: %s. I do not know them yet. Do you?" % what.split(" (")[0].lower(),
           ip=rec.get("ip"), cool_key="new:" + key, cool=86400)
    stat("strangers")


# ------------------------------------------------------------------ daily intel from the web
KEV = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"


def watch_words():
    w = set(WATCH_BASE)
    try:
        import devices
        for r in devices.REG["devices"].values():
            v = (r.get("vendor") or "").split(" ")[0].strip(",.").lower()
            if len(v) > 3 and "private" not in v: w.add(v)
    except Exception: pass
    return re.compile("|".join(re.escape(x) for x in sorted(w)), re.I)


def intel():
    req = urllib.request.Request(KEV, headers={"User-Agent": "byoj-guardian/2.0"})
    with urllib.request.urlopen(req, timeout=60) as r: d = json.loads(r.read())
    cut = time.strftime("%F", time.localtime(_now() - 14 * 86400))
    rx = watch_words()
    items = [{"cve": v["cveID"], "what": "%s %s" % (v.get("vendorProject", ""), v.get("product", "")), "name": v.get("vulnerabilityName", ""),
              "added": v.get("dateAdded", ""), "due": v.get("dueDate", ""), "ransom": v.get("knownRansomwareCampaignUse") == "Known"}
             for v in d.get("vulnerabilities", []) if v.get("dateAdded", "") >= cut and rx.search(v.get("vendorProject", "") + " " + v.get("product", ""))]
    items.sort(key=lambda x: x["added"], reverse=True)
    first = not S["intel"].get("at")
    seen = set(S["intel"].get("seen", []))
    fresh = [i for i in items if i["cve"] not in seen]
    S["intel"].update(at=int(_now()), items=items[:40], seen=sorted(seen | {i["cve"] for i in items})[-500:], total=len(d.get("vulnerabilities", [])), error="")
    if fresh and not first:
        report("intel", "scroll", "warn" if any(i["ransom"] for i in fresh) else "info", "New threats in the wild",
               "; ".join("%s (%s)" % (i["what"].strip(), i["cve"]) for i in fresh[:4]) + (" and %d more" % (len(fresh) - 4) if len(fresh) > 4 else "") +
               ". Attackers are using these now (CISA list). Check the affected machines are updated.",
               "Word from the outside. %d new weaknesses are being used by attackers, %s among them. Keep your armour current." %
               (len(fresh), fresh[0]["what"].strip()))
    elif first:
        report("intel", "scroll", "info", "Threat scroll received", "%d actively-exploited flaws were added in the last 2 weeks for software like yours. "
               "%s checks CISA's list every day." % (len(items), ninja()), "I have read today's scroll of enemies. I know their faces now.")


# ------------------------------------------------------------------ loop
def run():
    load()
    if not S["started"]:
        S["started"] = int(_now())
        report("vow", "vow", "info", "%s has taken his post" % ninja(),
               "Your guardian %s watches the gate: the front door of %s, strangers on your network, the daily threat scroll%s. "
               "He reports everything here and in a voice of his own. He blocks nothing unless you turn auto-block on." %
               (ninja(), keeper(), " and your router" if T.ROUTER else ""),
               "I am %s. I vow to keep this home safe. %s sees all; I guard the gate." % (ninja(), keeper()))
    save()
    threading.Thread(target=door_listener, daemon=True, name="kage-door").start()
    n = 0
    while True:
        try:
            if _now() - S["intel"].get("at", 0) > 86400:
                try: intel()
                except Exception as e: S["intel"]["error"] = str(e)[:160]; S["intel"]["at"] = _now() - 86400 + 3600   # retry in an hour
            door_check()
            if T.ROUTER:
                if n % 10 == 0: wan()
                chunks, eve = read_new()
                on_filter(chunks.get("filter", {}).get("lines", []))
                on_pfb(chunks.get("pfb", {}).get("lines", []))
                on_dnsbl(chunks.get("dnsbl", {}).get("lines", []))
                on_eve(eve)
                expire()
            S["error"] = ""
        except Exception as e:
            S["error"] = str(e)[:200]
            HUB and HUB.log("KAGE error: %s" % e)
        S["last_cycle"] = int(_now()); save(); n += 1
        time.sleep(EVERY)


def start(hub):
    global HUB
    HUB = hub
    threading.Thread(target=run, daemon=True, name="kage").start()


def public_view():
    with LOCK:
        st = S["stats"] if S["stats"].get("day") == time.strftime("%F") else {}
        return {"name": ninja(), "keeper": keeper(), "autoblock": bool(S.get("autoblock")), "can_block": router_is_pfsense(),
                "router": bool(T.ROUTER), "incidents": S["incidents"][-60:], "blocks": S["blocks"], "allow": S["allow"], "stats": st,
                "wan": {k: v for k, v in S["wan"].items() if not k.startswith("bytes")},
                "intel": {k: S["intel"].get(k) for k in ("at", "items", "feeds", "error", "total")}, "suricata": S["suricata"],
                "last_cycle": S["last_cycle"], "error": S["error"], "watching": sorted(set(_hits) | set(_door))[:20]}


def owner(action, arg):
    """Owner buttons in his scroll (the bridge has already checked it is the admin)."""
    arg = str(arg or "").strip()
    if action == "rename":
        n = clean_name(arg) or new_name()
        old = ninja()
        with LOCK: S["name"] = n; save()
        report("vow", "vow", "info", "A new name", "%s is now called %s." % (old, n), "From this day I am %s. My vow stands." % n)
        return {"ok": True, "message": "Your guardian is now called %s." % n, "name": n}
    if action in ("autoblock_on", "autoblock_off"):
        with LOCK: S["autoblock"] = action == "autoblock_on"; save()
        note = "" if router_is_pfsense() or action == "autoblock_off" else " It takes effect once a pfSense router is connected (JARVIS_ROUTER)."
        report("vow", "bow", "info", "Auto-block " + ("on" if S["autoblock"] else "off"),
               ("%s may now block attackers at the router for 24 hours." if S["autoblock"] else "%s will only watch and report.") % ninja() + note,
               "As you wish.")
        return {"ok": True, "message": "Auto-block is %s.%s" % ("on" if S["autoblock"] else "off", note)}
    try: ipaddress.ip_address(arg)
    except ValueError: return {"ok": False, "message": "not an IP address"}
    ip = arg
    if action == "unblock":
        ok, msg = unblock(ip); report("release", "bow", "action", "Block lifted", "The owner lifted the block on %s." % ip, "As you wish. The gate is open to him again.", ip=ip)
    elif action == "block":
        ok, msg = block(ip, "blocked by the owner", by="owner")
    elif action == "allow":
        with LOCK:
            if ip not in S["allow"]: S["allow"].append(ip)
            save()
        if ip in S["blocks"]: unblock(ip)
        ok, msg = True, "%s will never be blocked automatically" % ip
    elif action == "unallow":
        with LOCK:
            S["allow"] = [x for x in S["allow"] if x != ip]; save()
        ok, msg = True, "%s removed from the allow list" % ip
    else: return {"ok": False, "message": "unknown action"}
    return {"ok": ok, "message": msg}
