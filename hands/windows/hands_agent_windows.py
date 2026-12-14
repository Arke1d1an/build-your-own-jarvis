#!/usr/bin/env python3
"""Jarvis Hands agent for Windows (pure Python, no extra packages).

Lets the owner's Jarvis see and control this computer's desktop, as the signed-in user (never admin).
It connects OUT to the Jarvis Hands hub (https://<jarvis>/hands/*), long-polls for work, and signs every message
with this computer's own secret (HMAC-SHA-384). The hub's HTTPS certificate is pinned to Jarvis's own root (ca.pem).
New computers only get in after the owner approves them (Jarvis HUD > Systems connected > APPROVE).

  pythonw jarvis_hands_agent.py            run (started at sign-in from the HKCU Run key)
  python  jarvis_hands_agent.py install    enrol + start at sign-in      ... uninstall   remove the Run key
  Pause:  create a file named PAUSED next to config.json (Jarvis then sees this computer as paused). Delete it to resume.
"""
import base64, ctypes, ctypes.wintypes as W, hashlib, hmac, json, os, secrets, socket, ssl, struct, subprocess, sys, time
import urllib.parse, urllib.request, zlib

VERSION = "py-win-1.0"
HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(HERE, "config.json")
CA = os.path.join(HERE, "ca.pem")
LOG = os.path.join(HERE, "agent.log")
PAUSED = os.path.join(HERE, "PAUSED")
MAX_W = 1568


def log(m):
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 2_000_000: os.replace(LOG, LOG + ".1")
        with open(LOG, "a", encoding="utf-8") as f: f.write(time.strftime("%F %T ") + m + "\n")
    except Exception: pass


def load_cfg():
    try: return json.load(open(CFG, encoding="utf-8"))
    except Exception: return {}


def save_cfg(c):
    tmp = CFG + ".tmp"; json.dump(c, open(tmp, "w", encoding="utf-8"), indent=1); os.replace(tmp, CFG)


def sign(key, *parts):
    return hmac.new(key.encode(), "|".join(str(p) for p in parts).encode(), hashlib.sha384).hexdigest()


# ------------------------------------------------------------------ HTTPS to the hub, pinned to Jarvis's root
def ctx():
    c = ssl.create_default_context(cafile=CA if os.path.exists(CA) else None)   # own root if given, else the system's (Tailscale HTTPS)
    c.check_hostname = True
    return c


def http(cfg, method, path, body=None, timeout=40):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(cfg["hub"].rstrip("/") + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx()) as r:
        return r.status, json.loads(r.read() or b"{}")


# ------------------------------------------------------------------ Windows plumbing
u32, g32, k32 = ctypes.windll.user32, ctypes.windll.gdi32, ctypes.windll.kernel32
try: u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))      # per-monitor v2: real pixels everywhere
except Exception:
    try: u32.SetProcessDPIAware()
    except Exception: pass

ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD), ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _IU(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("pad", ctypes.c_byte * 32)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", W.DWORD), ("u", _IU)]


def send(*inputs):
    arr = (INPUT * len(inputs))(*inputs)
    u32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))


def mouse(flags, data=0):
    i = INPUT(type=0); i.u.mi = MOUSEINPUT(0, 0, data & 0xFFFFFFFF, flags, 0, 0); return i


def kbd(vk=0, scan=0, flags=0):
    i = INPUT(type=1); i.u.ki = KEYBDINPUT(vk, scan, flags, 0, 0); return i


def screen_size():
    return u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)


SCALE = {"k": 1.0}          # screenshot pixel -> screen pixel


def to_screen(x, y):
    k = SCALE["k"]; return int(round(float(x) * k)), int(round(float(y) * k))


def png(w, h, rgb):
    raw = b"".join(b"\x00" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


class BMIH(ctypes.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD), ("biBitCount", W.WORD),
                ("biCompression", W.DWORD), ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG),
                ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]


def grab(sx, sy, sw, sh, ow, oh):
    """Capture screen rect (sx,sy,sw,sh) scaled to ow x oh; returns PNG bytes."""
    hdc = u32.GetDC(0); mdc = g32.CreateCompatibleDC(hdc); bmp = g32.CreateCompatibleBitmap(hdc, ow, oh)
    old = g32.SelectObject(mdc, bmp)
    try:
        g32.SetStretchBltMode(mdc, 4)                                    # HALFTONE: smooth downscale
        g32.StretchBlt(mdc, 0, 0, ow, oh, hdc, sx, sy, sw, sh, 0x00CC0020 | 0x40000000)   # SRCCOPY | CAPTUREBLT
        bi = BMIH(ctypes.sizeof(BMIH), ow, -oh, 1, 32, 0, 0, 0, 0, 0, 0)
        buf = ctypes.create_string_buffer(ow * oh * 4)
        g32.GetDIBits(mdc, bmp, 0, oh, buf, ctypes.byref(bi), 0)
        bgra = buf.raw; rgb = bytearray(ow * oh * 3)
        rgb[0::3] = bgra[2::4]; rgb[1::3] = bgra[1::4]; rgb[2::3] = bgra[0::4]
        return png(ow, oh, bytes(rgb))
    finally:
        g32.SelectObject(mdc, old); g32.DeleteObject(bmp); g32.DeleteDC(mdc); u32.ReleaseDC(0, hdc)


def img(data, note):
    return {"content": [{"type": "image", "data": base64.b64encode(data).decode(), "mimeType": "image/png"},
                        {"type": "text", "text": note}]}


def text(t, err=False):
    r = {"content": [{"type": "text", "text": str(t)[-30000:]}]}
    if err: r["isError"] = True
    return r


VK = {"enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20, "backspace": 0x08, "delete": 0x2E,
      "del": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28,
      "left": 0x25, "right": 0x27, "ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "cmd": 0x11,
      "meta": 0x5B, "capslock": 0x14, "printscreen": 0x2C, "menu": 0x5D, "plus": 0xBB, "minus": 0xBD, "comma": 0xBC,
      "period": 0xBE, "volumeup": 0xAF, "volumedown": 0xAE, "mute": 0xAD, "playpause": 0xB3}
EXT = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x26, 0x28, 0x25, 0x27, 0x5B, 0x5D}


def vk_of(name):
    n = name.strip().lower()
    if n in VK: return VK[n]
    if len(n) > 1 and n[0] == "f" and n[1:].isdigit(): return 0x6F + int(n[1:])
    if len(n) == 1:
        r = u32.VkKeyScanW(ord(n))
        if r != -1: return r & 0xFF
    raise ValueError(f"unknown key '{name}'")


def press_combo(combo):
    keys = [vk_of(k) for k in combo.replace(" ", "").split("+") if k]
    fl = lambda v: 1 if v in EXT else 0
    send(*[kbd(v, 0, fl(v)) for v in keys]); time.sleep(0.03)
    send(*[kbd(v, 0, fl(v) | 2) for v in reversed(keys)])


BTN = {"left": (0x2, 0x4), "right": (0x8, 0x10), "middle": (0x20, 0x40)}


def windows_list():
    out = []
    PROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)

    def cb(h, _):
        if u32.IsWindowVisible(h) and not u32.GetWindow(h, 4):
            n = u32.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1); u32.GetWindowTextW(h, b, n + 1)
                pid = W.DWORD(); u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                out.append((h, b.value, pid.value, bool(u32.IsIconic(h))))
        return True
    u32.EnumWindows(PROC(cb), 0)
    return out


def proc_name(pid):
    h = k32.OpenProcess(0x1000, False, pid)
    if not h: return ""
    try:
        b = ctypes.create_unicode_buffer(520); n = W.DWORD(520)
        return os.path.basename(b.value) if k32.QueryFullProcessImageNameW(h, 0, b, ctypes.byref(n)) else ""
    finally: k32.CloseHandle(h)


def focus(h):
    if u32.IsIconic(h): u32.ShowWindow(h, 9)
    send(kbd(0x12), kbd(0x12, 0, 2))                    # a key press lets this process move the foreground
    u32.SetForegroundWindow(h); u32.BringWindowToTop(h)


def start_menu_find(name):
    n = name.lower(); hits = []
    for root in (os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu"), os.path.expandvars(r"%PROGRAMDATA%\Microsoft\Windows\Start Menu"),
                 os.path.expanduser(r"~\Desktop"), r"C:\Users\Public\Desktop"):
        for dp, _, fs in os.walk(root):
            for f in fs:
                if f.lower().endswith((".lnk", ".url", ".appref-ms")) and n in f.lower(): hits.append(os.path.join(dp, f))
    hits.sort(key=lambda p: (len(os.path.basename(p)), p)); return hits[0] if hits else None


# ------------------------------------------------------------------ the tools
def run_tool(tool, a):
    sw, sh = screen_size()
    if tool == "info":
        return text(json.dumps({"name": socket.gethostname(), "os": "Windows %d.%d build %d" % sys.getwindowsversion()[:3],
                                "screen": [sw, sh], "user": os.environ.get("USERNAME"), "shell": "PowerShell 5.1",
                                "agent": VERSION, "paused": os.path.exists(PAUSED)}))
    if tool == "wait":
        time.sleep(max(0, min(30, float(a.get("seconds", 1))))); return text("waited")
    if tool == "screenshot":
        k = max(1.0, sw / MAX_W); ow, oh = int(sw / k), int(sh / k); SCALE["k"] = sw / ow
        return img(grab(0, 0, sw, sh, ow, oh), f"Screen {sw}x{sh}, image {ow}x{oh}. Coordinates are in this image.")
    if tool == "zoom":
        x0, y0 = to_screen(a["x0"], a["y0"]); x1, y1 = to_screen(a["x1"], a["y1"])
        x0, x1 = sorted((max(0, x0), min(sw, x1))); y0, y1 = sorted((max(0, y0), min(sh, y1)))
        w, h = max(1, x1 - x0), max(1, y1 - y0); k = max(1.0, w / MAX_W, h / 1200)
        return img(grab(x0, y0, w, h, int(w / k), int(h / k)), f"Region ({a['x0']},{a['y0']})-({a['x1']},{a['y1']}) at full resolution.")
    if tool in ("click", "move"):
        x, y = to_screen(a["x"], a["y"]); u32.SetCursorPos(x, y); time.sleep(0.05)
        if tool == "move": return text(f"moved to ({a['x']},{a['y']})")
        down, up = BTN.get(a.get("button", "left"), BTN["left"]); mods = [m for m in (a.get("modifiers") or "").split("+") if m]
        if mods: send(*[kbd(vk_of(m)) for m in mods])
        for _ in range(max(1, min(3, int(a.get("count", 1))))): send(mouse(down), mouse(up)); time.sleep(0.06)
        if mods: send(*[kbd(vk_of(m), 0, 2) for m in reversed(mods)])
        return text(f"clicked {a.get('button', 'left')} x{a.get('count', 1)} at ({a['x']},{a['y']})")
    if tool == "drag":
        down, up = BTN.get(a.get("button", "left") or "left", BTN["left"])
        x1, y1 = to_screen(a["x1"], a["y1"]); x2, y2 = to_screen(a["x2"], a["y2"])
        u32.SetCursorPos(x1, y1); time.sleep(0.05); send(mouse(down))
        for i in range(1, 21): u32.SetCursorPos(x1 + (x2 - x1) * i // 20, y1 + (y2 - y1) * i // 20); time.sleep(0.015)
        send(mouse(up)); return text("dragged")
    if tool == "scroll":
        x, y = to_screen(a["x"], a["y"]); u32.SetCursorPos(x, y)
        send(mouse(0x0800, -120 * int(a["amount"]))); return text(f"scrolled {a['amount']}")
    if tool == "type_text":
        for ch in str(a["text"]):
            if ch == "\n": press_combo("enter"); continue
            for cu in struct.unpack("<%dH" % (len(ch.encode("utf-16-le")) // 2), ch.encode("utf-16-le")):
                send(kbd(0, cu, 4), kbd(0, cu, 4 | 2))
            time.sleep(0.004)
        return text(f"typed {len(a['text'])} characters")
    if tool == "key":
        for _ in range(max(1, min(50, int(a.get("repeat", 1))))): press_combo(a["combo"]); time.sleep(0.04)
        return text(f"pressed {a['combo']}")
    if tool == "list_windows":
        return text("\n".join(f"{t}  [{proc_name(p)}]" + (" (minimized)" if m else "") for _, t, p, m in windows_list()) or "no windows")
    if tool == "focus_window":
        want = str(a["title"]).lower()
        for h, t, p, _ in windows_list():
            if want in t.lower() or want in proc_name(p).lower(): focus(h); return text(f"focused: {t}")
        return text(f"no window matching '{a['title']}'", True)
    if tool == "open_app":
        n = str(a["name"]).strip(); target = n if os.path.exists(os.path.expandvars(n)) else start_menu_find(n)
        try:
            if target: os.startfile(os.path.expandvars(target))
            else: subprocess.Popen(["cmd", "/c", "start", "", n], creationflags=0x08000000)
            return text(f"opened {target or n}")
        except Exception as e: return text(f"could not open '{n}': {e}", True)
    if tool == "run_shell":
        t = max(1, min(600, int(a.get("timeout", 120))))
        try:
            p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", a["command"]], capture_output=True,
                               timeout=t, creationflags=0x08000000, cwd=os.path.expanduser("~"))
            dec = lambda b: b.decode("utf-8", "replace") if b else ""
            return text(f"exit {p.returncode}\n{dec(p.stdout)}" + (f"\n[stderr]\n{dec(p.stderr)}" if p.stderr else ""), p.returncode != 0)
        except subprocess.TimeoutExpired: return text(f"timed out after {t} s", True)
    return text(f"unknown tool {tool}", True)


# ------------------------------------------------------------------ main loop
def info():
    sw, sh = screen_size()
    return {"screen": [sw, sh], "hostname": socket.gethostname(), "user": os.environ.get("USERNAME"), "agent": VERSION,
            "paused": os.path.exists(PAUSED)}


def enrol(cfg):
    if not cfg.get("key"): cfg["key"] = secrets.token_urlsafe(32); save_cfg(cfg)
    if not cfg.get("req"):
        code, r = http(cfg, "POST", "/hands/enroll", {"name": cfg["name"], "key": cfg["key"], "os": "windows"})
        cfg["req"] = {"id": r["id"], "secret": r["secret"]}; save_cfg(cfg)
        log(f"asked to join as {cfg['name']}; waiting for the owner's approval")
    while True:
        q = urllib.parse.urlencode(cfg["req"])
        try: code, r = http(cfg, "GET", "/hands/enroll/status?" + q)
        except urllib.error.HTTPError as e:
            if e.code == 404: cfg.pop("req"); save_cfg(cfg); return enrol(cfg)
            raise
        if r.get("state") == "approved": cfg["approved"] = True; cfg.pop("req"); save_cfg(cfg); log("approved"); return
        if r.get("state") == "rejected": log("the owner rejected this computer"); sys.exit(2)
        time.sleep(10)


def serve():
    cfg = load_cfg()
    if not cfg.get("hub"): log("not configured"); sys.exit(1)
    done = {}
    while True:
        try:
            if not cfg.get("approved"): enrol(cfg)
            ts = int(time.time()); name = cfg["name"]
            q = urllib.parse.urlencode({"name": name, "ts": ts, "sig": sign(cfg["key"], "poll", name, ts), "info": json.dumps(info())})
            code, r = http(cfg, "GET", "/hands/agent/poll?" + q, timeout=40)
            for j in r.get("jobs", []):
                payload = j["payload"]
                if not hmac.compare_digest(sign(cfg["key"], "job", hashlib.sha384(payload.encode()).hexdigest(), name), j.get("sig", "")):
                    log("dropped a job with a bad signature"); continue
                job = json.loads(payload)
                if job["id"] in done or abs(time.time() - job["ts"]) > 300: continue
                done[job["id"]] = time.time()
                if os.path.exists(PAUSED): res = text("This computer is PAUSED by its owner (Jarvis Hands).", True)
                else:
                    try: res = run_tool(job["tool"], job.get("args") or {})
                    except Exception as e: res = text(f"error: {e}", True)
                log(f"{job['tool']} {json.dumps(job.get('args'))[:200]} -> {'error' if res.get('isError') else 'ok'}")
                body = json.dumps(res); ts2 = int(time.time())
                http(cfg, "POST", "/hands/agent/result", {"name": name, "id": job["id"], "ts": ts2, "body": body,
                     "sig": sign(cfg["key"], "result", job["id"], hashlib.sha384(body.encode()).hexdigest(), name, ts2)}, timeout=60)
            for k in [k for k, t in done.items() if time.time() - t > 900]: done.pop(k)
        except urllib.error.HTTPError as e:
            log(f"hub said {e.code}"); time.sleep(15)
            if e.code == 401: cfg = load_cfg()
        except Exception as e:
            log(f"connection problem: {e}"); time.sleep(10)


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def install(hub, name):
    import winreg
    cfg = load_cfg(); cfg.update(hub=hub, name=name); save_cfg(cfg)
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "JarvisHands", 0, winreg.REG_SZ, f'"{pyw}" "{os.path.abspath(__file__)}"')
    print(f"Configured {name} -> {hub}; starts at sign-in.")


def uninstall():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k: winreg.DeleteValue(k, "JarvisHands")
    except FileNotFoundError: pass
    print("Removed from sign-in.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "install": install(sys.argv[2], sys.argv[3])
    elif len(sys.argv) > 1 and sys.argv[1] == "uninstall": uninstall()
    elif len(sys.argv) > 1 and sys.argv[1] == "selftest":
        cfg = {}
        for t, a in (("info", {}), ("list_windows", {}), ("screenshot", {})):
            r = run_tool(t, a); c = r["content"][0]
            print(t, "->", (c.get("text") or "")[:300] if c["type"] == "text" else f"PNG {len(base64.b64decode(c['data']))} bytes")
    else: serve()
