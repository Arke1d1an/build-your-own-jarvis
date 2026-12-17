#!/usr/bin/env python3
# Jarvis Hands hub: gives your assistant's Claude Code one MCP server ("pc") to see and control your computers.
# Each computer runs the Jarvis Hands agent, which connects OUT to this hub (HTTPS through the proxy) and long-polls
# for work. Every message both ways is signed with that computer's own secret (HMAC-SHA-384); nothing secret crosses
# the wire after enrolment, and new computers only get in when the owner approves them in the HUD.
# The machine database (with each computer's key) is encrypted at rest (vault.py, AES-256-GCM).
#   hands_hub.py serve            :8789   /mcp (Claude Code, local only), /hands/* (agents, through the proxy)
#   hands_hub.py list             computers, online state, pending requests
#   hands_hub.py approve NAME     accept a waiting computer        hands_hub.py reject NAME | remove NAME
import hashlib, hmac, json, os, secrets, sys, threading, time, re, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vault  # noqa: E402

DATA = os.path.join(vault.DATA, "hands")
os.makedirs(DATA, mode=0o700, exist_ok=True)
DB = os.path.join(DATA, "machines.enc")
CA = os.environ.get("JARVIS_CA_FILE", "/caddy-data/public/root.crt")   # the proxy's own root (public copy; see docker-compose.yml)
LOG = os.path.join(DATA, "hub.log")
AGENTS = os.path.join(HERE, "hands-agents")      # agent code served to new computers
PUBLIC_URL = os.environ.get("JARVIS_PUBLIC_URL", "").rstrip("/")   # how computers reach this assistant
PORT = int(os.environ.get("JARVIS_HANDS_HUB_PORT", "8789"))
LOCK = threading.RLock()
ONLINE_S = 45
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")

STATE = {}            # name -> {"last": t, "info": {...}, "jobs": [job], "cv": Condition}
RESULTS = {}          # job id -> result
RES_CV = threading.Condition()


def log(m):
    with open(LOG, "a") as f: f.write(time.strftime("%F %T ") + m + "\n")


def load():
    d = vault.read_json(DB, "hands", None) or {}
    d.setdefault("hub_token", secrets.token_urlsafe(32)); d.setdefault("machines", {}); d.setdefault("pending", {})
    d.setdefault("decided", {}); return d


def save(d):
    vault.write_json(DB, "hands", d)


def local_only(handler):
    """True only for requests from inside this container (the bridge, Claude Code), never through the proxy."""
    return handler.client_address[0] in ("127.0.0.1", "::1") and not handler.headers.get("X-Forwarded-For")


def sign(key, *parts):
    return hmac.new(key.encode(), "|".join(str(p) for p in parts).encode(), hashlib.sha384).hexdigest()


def st(name):
    with LOCK:
        return STATE.setdefault(name, {"last": 0, "info": {}, "jobs": [], "cv": threading.Condition()})


def online(name): return time.time() - st(name)["last"] < ONLINE_S


# ------------------------------------------------------------------ systems list + network discovery
# Every 2 minutes the hub looks at your network so the assistant, the network map and the "Systems connected" panel know
# which machines exist, which are on, and which are not connected yet. On Linux the lanscan helper (host network) adds
# MAC addresses and your router's address; without it (Docker Desktop) the hub pings from here and devices are known by
# IP address. Set by the installer: JARVIS_LAN (e.g. 192.168.1.0/24, or empty to turn scanning off), optionally
# JARVIS_PVE (root@<proxmox-ip>) and JARVIS_ROUTER (admin@<router-ip>), reached with the assistant's own SSH key.
import ipaddress, socket, subprocess
from concurrent.futures import ThreadPoolExecutor
LAN = os.environ.get("JARVIS_LAN", "")
PVE = os.environ.get("JARVIS_PVE", "")
ROUTER = os.environ.get("JARVIS_ROUTER", "")
PVE_KEY = os.path.join(vault.DATA, "ssh", "id_ed25519")
NEIGH = os.path.join(vault.DATA, "lan", "neigh.json")
SCAN_EVERY = 120
PROBE_PORTS = (22, 445, 3389, 5900, 8006, 80, 443)   # computers that ignore ping still answer on one of these
FOUND = {"at": 0, "devices": [], "error": "", "gateway": "", "lanscan": False}


def _host(target): return target.split("@", 1)[-1].split(":")[0] if target else ""


def _ping(ip):
    try:
        if subprocess.run(["ping", "-c", "1", "-W", "1", ip], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
            return True
    except Exception: pass
    for port in PROBE_PORTS:
        try:
            with socket.create_connection((ip, port), timeout=0.4): return True
        except ConnectionRefusedError: return True       # something answered: the host is up
        except OSError: pass
    return False


def _lanscan():
    """The helper's last sweep, if it is running and recent: ({ip: (mac, alive)}, gateway, {own ip})."""
    try:
        j = json.load(open(NEIGH))
        if time.time() - j.get("at", 0) < 300:
            return {ip: tuple(v) for ip, v in j.get("neigh", {}).items()}, j.get("gateway", ""), set(j.get("self", {}))
    except Exception: pass
    return None


def _pve_vms():
    """{mac: {"vmid", "name", "status"}} from Proxmox, through the assistant's own SSH key."""
    if not PVE or not os.path.exists(PVE_KEY): return {}
    cmd = ("for f in /etc/pve/qemu-server/*.conf; do v=$(basename $f .conf); "
           "echo \"$v|$(grep -m1 '^name:' $f | cut -d' ' -f2)|$(qm status $v | cut -d' ' -f2)|$(grep -oiE '^net[0-9]+: [a-z0-9]+=[0-9a-f:]{17}' $f | grep -oiE '[0-9a-f:]{17}' | tr '\\n' ' ')\"; done")
    try:
        r = subprocess.run(["ssh", "-i", PVE_KEY, "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "StrictHostKeyChecking=accept-new",
                            "-o", "UserKnownHostsFile=" + os.path.join(vault.DATA, "ssh", "known_hosts"), PVE, cmd],
                           capture_output=True, text=True, timeout=25)
    except Exception: return {}
    vms = {}
    for ln in r.stdout.splitlines():
        p = ln.split("|")
        if len(p) == 4:
            for mac in p[3].split(): vms[mac.lower()] = {"vmid": p[0], "name": p[1], "status": p[2]}
    return vms


def _known():
    try:
        import devices
        return devices.known()
    except Exception: return {}


def scan():
    if not LAN:
        FOUND.update(at=time.time(), devices=[], error="network scanning is off (no JARVIS_LAN)"); return
    try:
        known = _known()
        net = ipaddress.ip_network(LAN, strict=False)
        ls = _lanscan()
        if ls:
            neigh, gateway, me = ls
            up = {ip for ip, (m, alive) in neigh.items() if alive}
        else:
            ips = [str(h) for h in net.hosts()][:1024]
            with ThreadPoolExecutor(64) as ex: up = {ip for ip, ok in zip(ips, ex.map(_ping, ips)) if ok}
            neigh, gateway, me = {}, "", set()
            if os.environ.get("JARVIS_HOST_IP"): me = {os.environ["JARVIS_HOST_IP"]}
        gateway = gateway or _host(ROUTER) or str(next(net.hosts()))
        vms = _pve_vms()
        try: import devices as _dv; reg = _dv.REG["devices"]
        except Exception: reg = {}
        d = load(); by_ip = {st(k).get("ip"): k for k in d["machines"] if st(k).get("ip")}
        by_word = {v.split(" ")[0].lower(): v for v in known.values()}
        devs, seen_vm = [], set()
        pve_ip, router_ip = _host(PVE), _host(ROUTER) or gateway
        for ip in sorted(up, key=lambda s: tuple(int(x) for x in s.split("."))):
            if ipaddress.ip_address(ip) not in net: continue
            mac = neigh.get(ip, ("", False))[0]; vm = vms.get(mac)
            k = mac or "ip:" + ip
            try: dns = socket.gethostbyaddr(ip)[0].split(".")[0]
            except Exception: dns = ""
            nb = ((reg.get(k) or {}).get("probe") or {}).get("netbios") or ""
            name = known.get(k) or (vm and vm["name"]) or ""
            if not name and (dns.lower() in by_word or nb.lower() in by_word):     # a saved machine on a new address
                name = by_word.get(dns.lower()) or by_word.get(nb.lower())
            name = name or dns
            if vm: seen_vm.add(vm["vmid"])
            enrolled = by_ip.get(ip) or next((m for m in d["machines"] if name and m.lower() == name.split(" ")[0].lower()), None)
            kind = ("self" if ip in me else "router" if ip == router_ip else "host" if ip == pve_ip else "vm" if vm else
                    "lab" if known.get(k) or enrolled else "device")
            devs.append({"ip": ip, "mac": mac, "name": name, "dns": dns, "up": True, "enrolled": enrolled, "kind": kind, "vmid": vm and vm["vmid"]})
        for mac, vm in vms.items():                 # VMs with no answer on the network (stopped, or no network)
            if vm["vmid"] in seen_vm: continue
            seen_vm.add(vm["vmid"])
            devs.append({"ip": "", "mac": mac, "name": vm["name"], "dns": "", "up": False, "kind": "vm", "vmid": vm["vmid"],
                         "status": vm["status"], "enrolled": next((k for k in d["machines"] if k.lower() == vm["name"].lower()), None)})
        here = {x["name"] for x in devs if x["kind"] == "lab"}
        for key, nm in known.items():               # your named machines not answering: keep them on the map as offline
            if nm in here: continue
            here.add(nm)
            r = reg.get(key) or {}
            devs.append({"ip": key[3:] if key.startswith("ip:") else r.get("ip") or "", "mac": "" if key.startswith("ip:") else key,
                         "name": nm, "dns": r.get("dns") or "", "up": False, "kind": "lab", "vmid": None, "last": r.get("last"),
                         "enrolled": next((m for m in d["machines"] if m.lower() == nm.split(" ")[0].lower()), None)})
        FOUND.update(at=time.time(), devices=devs, gateway=router_ip, lanscan=bool(ls),
                     error="" if vms or not PVE else "Proxmox list unavailable (is the assistant's SSH key on it?)")
        try:
            import devices
            devices.on_scan(devs)
        except Exception as e: log("devices: %s" % e)
    except Exception as e:
        FOUND.update(at=time.time(), error=str(e)[:200])


def scanner():
    while True:
        scan(); time.sleep(SCAN_EVERY if not _lanscan() else 60)


def systems():
    d = load(); now = time.time(); out = []
    for k, m in sorted(d["machines"].items()):
        s = st(k); i = s["info"] or {}; last = max(s["last"], m.get("seen", 0))
        out.append({"name": k, "os": m.get("os", "?"), "online": online(k), "added": m.get("added"),
                    "last_seen": round(now - last) if last else None, "ip": s.get("ip"),
                    "screen": i.get("screen"), "user": i.get("user"), "host": i.get("hostname"), "paused": bool(i.get("paused")),
                    "agent": i.get("agent")})
    pend = [{"name": k, "os": p["os"], "asked": p["asked"], "from": p.get("from")} for k, p in d["pending"].items()]
    try: import telemetry; tel = telemetry.snapshot()
    except Exception as e: tel = {"nodes": {}, "errors": {"telemetry": str(e)[:200]}}
    try: import devices; dv = devices.public(); ctl = devices.controls()
    except Exception as e: dv, ctl = {"devices": {}, "events": [], "error": str(e)[:200]}, {}
    try: import guardian; gd = guardian.public_view()
    except Exception as e: gd = {"error": str(e)[:200]}
    return {"systems": out, "pending": pend, "found": FOUND["devices"], "scanned": round(now - FOUND["at"]) if FOUND["at"] else None,
            "scan_error": FOUND["error"], "gateway": FOUND["gateway"], "lanscan": FOUND["lanscan"], "lan": LAN,
            "telemetry": tel, "devices": dv["devices"], "events": dv["events"], "controls": ctl, "guardian": gd}


# ------------------------------------------------------------------ installers for new computers
# The HUD shows a one-line command per OS. The installer it downloads is generated here with this assistant's address,
# its HTTPS root (only when it uses its own certificate, not Tailscale's public one) and the agent's SHA-384 checksum.
AGENT_FILES = {"hands_agent_windows.py": "windows/hands_agent_windows.py", "hands_agent_macos.py": "macos/hands_agent_macos.py",
               "hands_agent_linux.py": "linux/hands_agent_linux.py"}
INSTALLERS = {"install-macos.sh": ("macos/install-macos.tmpl.sh", "hands_agent_macos.py"),
              "install-windows.ps1": ("windows/install-windows.tmpl.ps1", "hands_agent_windows.py"),
              "install-linux.sh": ("linux/install-linux.tmpl.sh", "hands_agent_linux.py")}


def _own_ca():
    """The proxy's root certificate, when computers must pin it (LAN address with the proxy's own certificate)."""
    if ".ts.net" in PUBLIC_URL or not os.path.exists(CA): return ""
    return open(CA).read().strip()


def download(fn):
    if fn in AGENT_FILES:
        p = os.path.join(AGENTS, AGENT_FILES[fn])
        return open(p, "rb").read() if os.path.isfile(p) else None
    tmpl, agent_fn = INSTALLERS.get(fn, (None, None))
    if not tmpl or not PUBLIC_URL: return None
    agent = download(agent_fn)
    t = open(os.path.join(AGENTS, tmpl), encoding="utf-8").read()
    t = (t.replace("__HUB__", PUBLIC_URL).replace("__CA__", _own_ca())
          .replace("__AGENT_SHA384__", hashlib.sha384(agent).hexdigest())
          .replace("__ASSISTANT__", os.environ.get("JARVIS_NAME", "Jarvis")))
    return t.replace("\r\n", "\n").encode() if fn.endswith(".sh") else t.replace("\r\n", "\n").replace("\n", "\r\n").encode()


def installers():
    """One-line install commands for the HUD (shown to the signed-in owner)."""
    if not PUBLIC_URL: return {}
    k = "k" if _own_ca() else ""
    out = {}
    b = download("install-macos.sh")
    if b:
        h = hashlib.sha384(b).hexdigest()
        out["macos"] = (f"curl -fsS{k} {PUBLIC_URL}/hands/dl/install-macos.sh -o /tmp/jh.sh && "
                        f"[ \"$(shasum -a 384 /tmp/jh.sh | cut -d' ' -f1)\" = \"{h}\" ] && bash /tmp/jh.sh")
    b = download("install-linux.sh")
    if b:
        h = hashlib.sha384(b).hexdigest()
        out["linux"] = (f"curl -fsS{k} {PUBLIC_URL}/hands/dl/install-linux.sh -o /tmp/jh.sh && "
                        f"[ \"$(sha384sum /tmp/jh.sh | cut -d' ' -f1)\" = \"{h}\" ] && bash /tmp/jh.sh")
    b = download("install-windows.ps1")
    if b:
        h = hashlib.sha384(b).hexdigest().upper()
        out["windows"] = (f"curl.exe -fsS{k} {PUBLIC_URL}/hands/dl/install-windows.ps1 -o $env:TEMP\\jh.ps1; "
                          f"if ((Get-FileHash $env:TEMP\\jh.ps1 -Algorithm SHA384).Hash -eq '{h}') "
                          f"{{ powershell -NoProfile -ExecutionPolicy Bypass -File $env:TEMP\\jh.ps1 }} else {{ 'Checksum mismatch: stopped.' }}")
    return out


# ------------------------------------------------------------------ tools for Claude Code
AGENT_TOOLS_FILE = os.path.join(DATA, "agent_tools.json")     # latest list announced by an agent
AGENT_TOOLS_DEFAULT = os.path.join(HERE, "agent_tools.json")


def tools(d):
    names = sorted(d["machines"])
    out = [{"name": "list_machines", "description": "List the owner's computers you can see and control (name, "
            "OS, online or not). Use a name as `machine` in the other tools.", "inputSchema": {"type": "object", "properties": {}}}]
    f = AGENT_TOOLS_FILE if os.path.exists(AGENT_TOOLS_FILE) else AGENT_TOOLS_DEFAULT
    at = json.load(open(f)) if os.path.exists(f) else []
    for t in at:
        t = json.loads(json.dumps(t))
        t["inputSchema"].setdefault("properties", {})["machine"] = {
            "type": "string", "description": "Which computer: " + (", ".join(names) or "none enrolled yet") +
            ". May be left out when only one is online."}
        t["description"] += " (on the chosen computer)"
        out.append(t)
    return out


def pick(d, name):
    ms = d["machines"]
    if name:
        for k in ms:
            if k.lower() == str(name).lower(): return k
        raise RuntimeError(f"no computer named '{name}'. Known: {', '.join(ms) or 'none'}")
    on = [k for k in ms if online(k)]
    if len(on) == 1: return on[0]
    raise RuntimeError("say which computer (machine): " + (", ".join(on) if on else "none is online"))


def call(d, name, args):
    if name == "list_machines":
        lines = []
        for k, m in sorted(d["machines"].items()):
            i = st(k)["info"]
            lines.append(f"{k}: {m.get('os', '?')}" + (f", screen {i['screen'][0]}x{i['screen'][1]}" if i.get("screen") else "") +
                         (", ONLINE" if online(k) else ", offline (off, locked, asleep, or Jarvis Hands stopped)") +
                         (" - PAUSED by the owner" if i.get("paused") else ""))
        if d["pending"]: lines.append("waiting for the owner's approval: " + ", ".join(d["pending"]))
        other = [f"{x['name'] or '?'} ({x['ip'] or 'VM ' + str(x.get('vmid'))}{', ' + x['status'] if x.get('status') else ''})"
                 for x in FOUND["devices"] if not x.get("enrolled") and x["kind"] in ("vm", "lab")]
        if other: lines.append("Machines seen on the network but NOT connected with Hands (no screen/shell control; "
                               "reach them over SSH or their web UI if you have access): " + ", ".join(other))
        nd = sum(1 for x in FOUND["devices"] if x["kind"] == "device" and not x.get("enrolled"))
        if nd: lines.append(f"Plus {nd} other devices answering on the LAN (phones, TVs, IoT...).")
        return {"content": [{"type": "text", "text": "\n".join(lines) or "no computers enrolled"}]}
    args = dict(args); mname = pick(d, args.pop("machine", None))
    if not online(mname):
        return {"content": [{"type": "text", "text": f"{mname} is offline: it is off, asleep or locked, or its owner "
                             "stopped Hands there."}], "isError": True}
    jid = uuid.uuid4().hex; s = st(mname)
    with s["cv"]:
        s["jobs"].append({"id": jid, "tool": name, "args": args, "ts": int(time.time())}); s["cv"].notify_all()
    limit = time.time() + (int(args.get("timeout", 120)) + 60 if name == "run_shell" else 150)
    with RES_CV:
        while jid not in RESULTS:
            left = limit - time.time()
            if left <= 0:
                with s["cv"]: s["jobs"] = [j for j in s["jobs"] if j["id"] != jid]
                return {"content": [{"type": "text", "text": f"{mname} did not answer in time"}], "isError": True}
            RES_CV.wait(min(left, 5))
        return RESULTS.pop(jid)


# ------------------------------------------------------------------ enrolment
def approve(name):
    with LOCK:
        d = load(); p = d["pending"].pop(name, None)
        if not p: return f"nothing waiting for {name}"
        d["machines"][name] = {"key": p["key"], "os": p["os"], "added": time.strftime("%F %T")}
        d["decided"][p["id"]] = {"state": "approved", "secret": p["secret"]}
        save(d); log(f"approved {name} ({p['os']})"); return f"approved {name} ({p['os']})"


def reject(name):
    with LOCK:
        d = load(); p = d["pending"].pop(name, None)
        if not p: return f"nothing waiting for {name}"
        d["decided"][p["id"]] = {"state": "rejected", "secret": p["secret"]}; save(d)
        log(f"rejected {name}"); return f"rejected {name}"


def remove(name):
    with LOCK:
        d = load()
        if name not in d["machines"]: return f"no computer named {name}"
        d["machines"].pop(name); save(d); log(f"removed {name}"); return f"removed {name}"


# ------------------------------------------------------------------ HTTP
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a): pass

    def _json(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _read(self):
        """Always consume the whole request body first, so an early answer (401/404) can't leave it in the
        kept-alive connection, where it would be misread as the next request."""
        n = int(self.headers.get("Content-Length", 0) or 0)
        if n > 32 * 2**20:
            self.close_connection = True; self._raw = b""; return
        self._raw = self.rfile.read(n) if n > 0 else b""

    def _body(self, limit=64 * 1024):
        if len(self._raw) > limit: raise ValueError("too big")
        return json.loads(self._raw or b"{}")

    def _agent(self, name, ts, sig, *parts):
        d = load(); m = d["machines"].get(name)
        if not m or abs(time.time() - int(ts)) > 120: return None
        return m if hmac.compare_digest(sign(m["key"], *parts, name, ts), sig or "") else None

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/hands/health": return self._json(200, {"ok": True})
        if u.path == "/online" and local_only(self):
            return self._json(200, {k: online(k) for k in load()["machines"]})
        if u.path == "/systems" and local_only(self):     # the bridge asks for the HUD
            res = systems(); res["installers"] = installers(); return self._json(200, res)
        if u.path.startswith("/hands/dl/"):             # agent code and installers (public code, no secrets); fixed list only
            fn = u.path[len("/hands/dl/"):]
            b = download(fn)
            if b is None: return self._json(404, {})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8"); self.send_header("Content-Length", str(len(b)))
            self.end_headers(); self.wfile.write(b); return
        if u.path == "/hands/ca.pem":
            b = open(CA, "rb").read() if os.path.exists(CA) else b""
            self.send_response(200 if b else 404); self.send_header("Content-Type", "application/x-pem-file")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        if u.path == "/hands/enroll/status":
            d = load(); rid, sec = q.get("id", ""), q.get("secret", "")
            dec = d["decided"].get(rid)
            if dec and hmac.compare_digest(dec["secret"], sec): return self._json(200, {"state": dec["state"]})
            if any(p["id"] == rid and hmac.compare_digest(p["secret"], sec) for p in d["pending"].values()):
                return self._json(200, {"state": "pending"})
            return self._json(404, {"state": "unknown"})
        if u.path == "/hands/agent/poll":                 # agent asks for work; held up to 25 s
            name = q.get("name", "")
            if not self._agent(name, q.get("ts", 0), q.get("sig"), "poll"): return self._json(401, {"error": "bad signature"})
            s = st(name); s["last"] = time.time()
            s["ip"] = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip() or "this machine"
            try: s["info"] = json.loads(q.get("info", "{}"))
            except Exception: pass
            with LOCK:                                    # remember "last seen" across hub restarts (written at most every 5 min)
                d0 = load(); m = d0["machines"][name]
                if time.time() - m.get("seen", 0) > 300: m["seen"] = int(time.time()); save(d0)
            with s["cv"]:
                if not s["jobs"]: s["cv"].wait(25)
                jobs, s["jobs"] = s["jobs"], []
            s["last"] = time.time()
            out = []
            for j in jobs:                                # payload is a JSON string; the signature covers its exact bytes
                payload = json.dumps({"id": j["id"], "ts": j["ts"], "tool": j["tool"], "args": j["args"]})
                out.append({"payload": payload, "sig": sign(m["key"], "job", hashlib.sha384(payload.encode()).hexdigest(), name)})
            return self._json(200, {"jobs": out})
        self._json(404, {})

    def do_POST(self):
        self._read()
        u = urlparse(self.path)
        if u.path in ("/systems/power", "/systems/probe", "/systems/name") and local_only(self):
            # local only: the bridge calls these after checking the signed-in Open WebUI user is the admin (owner)
            try: b = self._body(); import devices
            except Exception: return self._json(400, {"error": "bad request"})
            if u.path.endswith("power"): res = devices.power(str(b.get("key", "")), str(b.get("action", "")), str(b.get("confirm", "")), str(b.get("who", "owner"))[:40])
            elif u.path.endswith("probe"): res = devices.reprobe(str(b.get("mac", "")))
            else: res = devices.set_name(str(b.get("mac", "")), str(b.get("label", "")))
            log("SYSTEMS %s %s" % (u.path, json.dumps(b)[:200])); return self._json(200, res)
        if u.path == "/systems/guard" and local_only(self):
            # local only: the guardian's owner buttons (rename / auto-block / unblock / block / allow); the bridge checked the admin
            try: b = self._body(); import guardian
            except Exception: return self._json(400, {"error": "bad request"})
            res = guardian.owner(str(b.get("action", "")), str(b.get("ip", "") or b.get("name", "")))
            log("KAGE owner %s %s by %s -> %s" % (b.get("action"), b.get("ip") or b.get("name"), b.get("who"), res.get("message"))); return self._json(200, res)
        if u.path in ("/systems/approve", "/systems/reject", "/systems/rescan") and local_only(self):
            # local only: the bridge calls these after checking the signed-in Open WebUI user is an admin
            try: b = self._body()
            except Exception: return self._json(400, {"error": "bad request"})
            if u.path.endswith("rescan"):
                threading.Thread(target=scan, daemon=True).start(); return self._json(200, {"ok": True})
            msg = (approve if u.path.endswith("approve") else reject)(str(b.get("name", "")))
            return self._json(200, {"ok": not msg.startswith("nothing"), "message": msg})
        if u.path == "/hands/enroll":
            try: b = self._body()
            except Exception: return self._json(400, {"error": "bad request"})
            name, key, os_ = str(b.get("name", "")), str(b.get("key", "")), str(b.get("os", ""))
            if not NAME_RE.match(name) or len(key) < 32 or os_ not in ("windows", "macos", "linux"):
                return self._json(400, {"error": "bad request"})
            with LOCK:
                d = load()
                if name in d["machines"]: return self._json(409, {"error": f"a computer named {name} is already enrolled"})
                if len(d["pending"]) >= 10: return self._json(429, {"error": "too many waiting requests"})
                rid, sec = secrets.token_hex(8), secrets.token_urlsafe(24)
                d["pending"][name] = {"id": rid, "secret": sec, "key": key, "os": os_, "asked": time.strftime("%F %T"),
                                      "from": self.headers.get("X-Forwarded-For", "this machine")}
                save(d)
            log(f"enrol request {name} ({os_}) from {self.headers.get('X-Forwarded-For', 'this machine')}")
            return self._json(200, {"id": rid, "secret": sec})
        if u.path == "/hands/agent/result":
            try: b = self._body(limit=32 * 2**20)
            except Exception: return self._json(400, {"error": "bad request"})
            name, jid, ts, body = str(b.get("name", "")), str(b.get("id", "")), b.get("ts", 0), str(b.get("body", ""))
            digest = hashlib.sha384(body.encode()).hexdigest()   # body: JSON string, signed as sent
            if not self._agent(name, ts, b.get("sig"), "result", jid, digest): return self._json(401, {"error": "bad signature"})
            st(name)["last"] = time.time()
            data = json.loads(body)
            if jid == "hello":                            # agent announces its tools and facts
                json.dump(data.get("tools", []), open(AGENT_TOOLS_FILE, "w")); st(name)["info"] = data.get("info", {})
                with LOCK:
                    d0 = load(); d0["machines"][name]["agent"] = (data.get("info") or {}).get("agent"); save(d0)
                return self._json(200, {"ok": True})
            with RES_CV:
                RESULTS[jid] = data; RES_CV.notify_all()
            return self._json(200, {"ok": True})
        if u.path != "/mcp" or not local_only(self):                     # /mcp never through the proxy
            return self._json(404, {})
        d = load()
        if not hmac.compare_digest(self.headers.get("Authorization", ""), f"Bearer {d['hub_token']}"):
            return self._json(401, {"error": "unauthorized"})
        try: msg = self._body(limit=4 * 2**20)
        except Exception: return self._json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}})
        mid, method, p = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:
            self.send_response(202); self.send_header("Content-Length", "0"); self.end_headers(); return
        if method == "initialize":
            res = {"protocolVersion": p.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                   "serverInfo": {"name": "jarvis-hands-hub", "version": "3.0"},
                   "instructions": "Control of the owner's own computers. list_machines, then screenshot, act, screenshot."}
        elif method == "tools/list":
            res = {"tools": tools(d)}
        elif method == "tools/call":
            try: res = call(d, p.get("name"), p.get("arguments") or {})
            except Exception as e: res = {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True}
        elif method == "ping":
            res = {}
        else:
            return self._json(200, {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "no method"}})
        self._json(200, {"jsonrpc": "2.0", "id": mid, "result": res})


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    if cmd == "serve":
        save(load()); log("hub started")
        try:                                              # live temps, parts, firmware, power (network map), the guardian
            import telemetry, devices, guardian
            telemetry.start(sys.modules[__name__]); devices.start(sys.modules[__name__]); guardian.start(sys.modules[__name__])
        except Exception as e: log("map modules not started: %s" % e)
        threading.Thread(target=scanner, daemon=True).start()
        class Srv(ThreadingHTTPServer):
            daemon_threads = True
            def handle_error(self, request, client_address):     # agents dropping idle keep-alive connections: not news
                if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)): super().handle_error(request, client_address)
        Srv(("0.0.0.0", PORT), H).serve_forever()        # reachable by the proxy container; /mcp etc. stay local_only
    elif cmd == "token":
        print(load()["hub_token"])
    elif cmd == "list":
        import urllib.request
        d = load()
        try: on = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/online", timeout=3))
        except Exception: on = {}
        for k, m in sorted(d["machines"].items()):
            print(f"{k}: {m['os']}, {'online' if on.get(k) else 'offline'} (added {m.get('added', '?')})")
        for k, p in d["pending"].items(): print(f"WAITING {k}: {p['os']}, asked {p['asked']} from {p.get('from') or '?'}")
        if not d["machines"] and not d["pending"]: print("no computers")
    elif cmd in ("approve", "reject", "remove") and len(sys.argv) > 2:
        print({"approve": approve, "reject": reject, "remove": remove}[cmd](sys.argv[2]))
    else:
        print("serve | list | approve NAME | reject NAME | remove NAME")
