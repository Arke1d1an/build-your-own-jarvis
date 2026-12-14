#!/usr/bin/env python3
"""Jarvis Hands agent for macOS (Python 3 from Xcode Command Line Tools; no extra packages).

Lets the owner's Jarvis see and control this Mac's desktop as the signed-in user (never admin). It connects OUT to the
Jarvis Hands hub (https://<jarvis>/hands/*), long-polls for work and signs every message with this Mac's own secret
(HMAC-SHA-384). The hub's HTTPS certificate is pinned to Jarvis's own root (ca.pem). The Mac only gets in after the
owner approves it (Jarvis HUD > Systems connected > APPROVE).

macOS asks once for two permissions for python3 (System Settings > Privacy & Security):
  Screen Recording (screenshots)  and  Accessibility (mouse and keyboard).
Pause: create a file named PAUSED next to config.json. Uninstall: bash uninstall.sh in this folder.
"""
import base64, ctypes, ctypes.util, hashlib, hmac, json, os, secrets, socket, ssl, subprocess, sys, tempfile, time
import urllib.error, urllib.parse, urllib.request

VERSION = "py-mac-1.0"
HERE = os.path.dirname(os.path.abspath(__file__))
CFG, CA, LOG, PAUSED = (os.path.join(HERE, n) for n in ("config.json", "ca.pem", "agent.log", "PAUSED"))
MAX_W = 1568


def log(m):
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 2_000_000: os.replace(LOG, LOG + ".1")
        with open(LOG, "a") as f: f.write(time.strftime("%F %T ") + m + "\n")
    except Exception: pass


def load_cfg():
    try: return json.load(open(CFG))
    except Exception: return {}


def save_cfg(c):
    tmp = CFG + ".tmp"; json.dump(c, open(tmp, "w"), indent=1); os.chmod(tmp, 0o600); os.replace(tmp, CFG)


def sign(key, *parts):
    return hmac.new(key.encode(), "|".join(str(p) for p in parts).encode(), hashlib.sha384).hexdigest()


def http(cfg, method, path, body=None, timeout=40):
    c = ssl.create_default_context(cafile=CA if os.path.exists(CA) else None)   # own root if given, else the system's (Tailscale HTTPS)
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(cfg["hub"].rstrip("/") + path, data=data, method=method, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=c) as r:
        return r.status, json.loads(r.read() or b"{}")


# ------------------------------------------------------------------ CoreGraphics through ctypes
CG = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
CF = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")


class CGPoint(ctypes.Structure): _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]
class CGSize(ctypes.Structure): _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]
class CGRect(ctypes.Structure): _fields_ = [("origin", CGPoint), ("size", CGSize)]


vp = ctypes.c_void_p
CG.CGMainDisplayID.restype = ctypes.c_uint32
CG.CGDisplayBounds.argtypes = [ctypes.c_uint32]; CG.CGDisplayBounds.restype = CGRect
CG.CGEventCreateMouseEvent.argtypes = [vp, ctypes.c_uint32, CGPoint, ctypes.c_uint32]; CG.CGEventCreateMouseEvent.restype = vp
CG.CGEventCreateKeyboardEvent.argtypes = [vp, ctypes.c_uint16, ctypes.c_bool]; CG.CGEventCreateKeyboardEvent.restype = vp
CG.CGEventCreateScrollWheelEvent.argtypes = [vp, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_int32]; CG.CGEventCreateScrollWheelEvent.restype = vp
CG.CGEventPost.argtypes = [ctypes.c_uint32, vp]
CG.CGEventSetFlags.argtypes = [vp, ctypes.c_uint64]
CG.CGEventSetIntegerValueField.argtypes = [vp, ctypes.c_uint32, ctypes.c_int64]
CG.CGEventKeyboardSetUnicodeString.argtypes = [vp, ctypes.c_ulong, ctypes.POINTER(ctypes.c_uint16)]
CG.CGWarpMouseCursorPosition.argtypes = [CGPoint]
CF.CFRelease.argtypes = [vp]
try:
    CG.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool; CG.CGRequestScreenCaptureAccess.restype = ctypes.c_bool
except AttributeError: pass
AX = ctypes.cdll.LoadLibrary("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
AX.AXIsProcessTrusted.restype = ctypes.c_bool

HID = 0
MOUSE = {"left": (1, 2, 6, 0), "right": (3, 4, 7, 1), "middle": (25, 26, 27, 2)}     # down, up, dragged, button number
FLAG = {"cmd": 1 << 20, "command": 1 << 20, "meta": 1 << 20, "win": 1 << 20, "shift": 1 << 17, "alt": 1 << 19,
        "option": 1 << 19, "opt": 1 << 19, "ctrl": 1 << 18, "control": 1 << 18, "fn": 1 << 23}
KC = {"a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15,
      "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29,
      "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38, "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44,
      "n": 45, "m": 46, ".": 47, "`": 50, "enter": 36, "return": 36, "tab": 48, "space": 49, "backspace": 51, "delete": 51,
      "forwarddelete": 117, "del": 117, "esc": 53, "escape": 53, "home": 115, "end": 119, "pageup": 116, "pagedown": 121,
      "left": 123, "right": 124, "down": 125, "up": 126, "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98,
      "f8": 100, "f9": 101, "f10": 109, "f11": 103, "f12": 111, "plus": 24, "minus": 27, "comma": 43, "period": 47,
      "volumeup": 72, "volumedown": 73, "mute": 74}


def display():
    b = CG.CGDisplayBounds(CG.CGMainDisplayID()); return b.size.width, b.size.height     # points (not Retina pixels)


SCALE = {"k": 1.0}


def to_pt(x, y):
    k = SCALE["k"]; return CGPoint(float(x) * k, float(y) * k)


def post(ev, flags=None):
    if flags is not None: CG.CGEventSetFlags(ev, flags)
    CG.CGEventPost(HID, ev); CF.CFRelease(ev)


def mouse_at(p, kind, btn=0, clicks=1):
    ev = CG.CGEventCreateMouseEvent(None, kind, p, btn)
    CG.CGEventSetIntegerValueField(ev, 1, clicks)            # kCGMouseEventClickState
    return ev


def combo_flags(mods):
    f = 0
    for m in mods:
        if m.lower() not in FLAG: raise ValueError(f"unknown modifier '{m}'")
        f |= FLAG[m.lower()]
    return f


def press_combo(combo):
    parts = [p for p in combo.replace(" ", "").split("+") if p]
    mods, key = [p for p in parts if p.lower() in FLAG], [p for p in parts if p.lower() not in FLAG]
    f = combo_flags(mods)
    if not key:
        return
    k = key[-1].lower()
    if k not in KC: raise ValueError(f"unknown key '{key[-1]}'")
    post(CG.CGEventCreateKeyboardEvent(None, KC[k], True), f); time.sleep(0.02)
    post(CG.CGEventCreateKeyboardEvent(None, KC[k], False), f)


def type_text(s):
    for ch in s:
        if ch == "\n": press_combo("enter"); continue
        u = ch.encode("utf-16-le"); arr = (ctypes.c_uint16 * (len(u) // 2)).from_buffer_copy(u)
        for down in (True, False):
            ev = CG.CGEventCreateKeyboardEvent(None, 0, down); CG.CGEventKeyboardSetUnicodeString(ev, len(arr), arr); post(ev, 0)
        time.sleep(0.006)


def sh(cmd, timeout=30):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def osa(script, timeout=20):
    r = sh(["osascript", "-e", script], timeout); return (r.stdout or r.stderr).strip()


def shot(region=None):
    """PNG of the main screen (or region in points), scaled to <= MAX_W wide. Returns (png bytes, width, height)."""
    fd, path = tempfile.mkstemp(suffix=".png"); os.close(fd)
    try:
        cmd = ["screencapture", "-x", "-m", "-t", "png"]
        if region: cmd += ["-R", "%d,%d,%d,%d" % region]
        sh(cmd + [path])
        if not os.path.getsize(path): raise RuntimeError("screencapture made no image: allow Screen Recording for python3")
        sh(["sips", "-Z", str(MAX_W), path])           # only shrinks when larger
        out = sh(["sips", "-g", "pixelWidth", "-g", "pixelHeight", path]).stdout.split()
        w, h = int(out[out.index("pixelWidth:") + 1]), int(out[out.index("pixelHeight:") + 1])
        return open(path, "rb").read(), w, h
    finally:
        try: os.remove(path)
        except OSError: pass


def img(data, note):
    return {"content": [{"type": "image", "data": base64.b64encode(data).decode(), "mimeType": "image/png"}, {"type": "text", "text": note}]}


def text(t, err=False):
    r = {"content": [{"type": "text", "text": str(t)[-30000:]}]}
    if err: r["isError"] = True
    return r


def perms():
    p = {"accessibility": bool(AX.AXIsProcessTrusted())}
    try: p["screen_recording"] = bool(CG.CGPreflightScreenCaptureAccess())
    except Exception: p["screen_recording"] = None
    return p


def run_tool(tool, a):
    pw, ph = display()
    if tool == "info":
        ver = sh(["sw_vers", "-productVersion"]).stdout.strip()
        return text(json.dumps({"name": socket.gethostname().split(".")[0], "os": "macOS " + ver, "screen_points": [pw, ph],
                                "user": os.environ.get("USER"), "shell": "zsh", "agent": VERSION, "permissions": perms(),
                                "paused": os.path.exists(PAUSED), "keys": "use cmd+... for shortcuts"}))
    if tool == "wait":
        time.sleep(max(0, min(30, float(a.get("seconds", 1))))); return text("waited")
    if tool == "screenshot":
        data, w, h = shot(); SCALE["k"] = pw / w
        return img(data, f"Screen {int(pw)}x{int(ph)} points, image {w}x{h}. Coordinates are in this image.")
    if tool == "zoom":
        p0, p1 = to_pt(a["x0"], a["y0"]), to_pt(a["x1"], a["y1"])
        x0, x1 = sorted((p0.x, p1.x)); y0, y1 = sorted((p0.y, p1.y))
        data, w, h = shot((x0, y0, max(1, x1 - x0), max(1, y1 - y0)))
        return img(data, f"Region ({a['x0']},{a['y0']})-({a['x1']},{a['y1']}) at full resolution.")
    if not AX.AXIsProcessTrusted() and tool in ("click", "move", "drag", "scroll", "type_text", "key"):
        return text("macOS blocks mouse/keyboard control until the owner allows python3 in System Settings > Privacy & Security > Accessibility.", True)
    if tool in ("click", "move"):
        p = to_pt(a["x"], a["y"]); CG.CGWarpMouseCursorPosition(p); post(mouse_at(p, 5)); time.sleep(0.05)   # 5 = mouse moved
        if tool == "move": return text(f"moved to ({a['x']},{a['y']})")
        d, u, _, b = MOUSE.get(a.get("button", "left"), MOUSE["left"])
        f = combo_flags([m for m in (a.get("modifiers") or "").split("+") if m]) or None
        n = max(1, min(3, int(a.get("count", 1))))
        for i in range(1, n + 1):
            post(mouse_at(p, d, b, i), f); time.sleep(0.03); post(mouse_at(p, u, b, i), f); time.sleep(0.06)
        return text(f"clicked {a.get('button', 'left')} x{n} at ({a['x']},{a['y']})")
    if tool == "drag":
        d, u, dr, b = MOUSE.get(a.get("button") or "left", MOUSE["left"])
        p1, p2 = to_pt(a["x1"], a["y1"]), to_pt(a["x2"], a["y2"])
        CG.CGWarpMouseCursorPosition(p1); post(mouse_at(p1, d, b)); time.sleep(0.05)
        for i in range(1, 21):
            p = CGPoint(p1.x + (p2.x - p1.x) * i / 20, p1.y + (p2.y - p1.y) * i / 20); post(mouse_at(p, dr, b)); time.sleep(0.015)
        post(mouse_at(p2, u, b)); return text("dragged")
    if tool == "scroll":
        p = to_pt(a["x"], a["y"]); CG.CGWarpMouseCursorPosition(p); post(mouse_at(p, 5))
        post(CG.CGEventCreateScrollWheelEvent(None, 1, 1, -int(a["amount"]) * 3))          # 1 = line units
        return text(f"scrolled {a['amount']}")
    if tool == "type_text":
        type_text(str(a["text"])); return text(f"typed {len(a['text'])} characters")
    if tool == "key":
        for _ in range(max(1, min(50, int(a.get("repeat", 1))))): press_combo(a["combo"]); time.sleep(0.04)
        return text(f"pressed {a['combo']}")
    if tool == "list_windows":
        r = osa('set out to ""\n'
                'tell application "System Events"\n'
                ' repeat with p in (every process whose background only is false)\n'
                '  set n to name of p\n'
                '  try\n'
                '   set ws to every window of p\n'
                '   if (count of ws) is 0 then set out to out & n & linefeed\n'
                '   repeat with w in ws\n'
                '    set out to out & n & ": " & (name of w as text) & linefeed\n'
                '   end repeat\n'
                '  on error\n'
                '   set out to out & n & linefeed\n'
                '  end try\n'
                ' end repeat\n'
                'end tell\n'
                'return out', 30)
        return text(r or "no windows (or Accessibility not allowed)")
    if tool == "focus_window":
        want = str(a["title"]).replace('"', '')
        r = osa('tell application "System Events"\n repeat with p in (every process whose background only is false)\n'
                f' if (name of p) contains "{want}" then\n set frontmost of p to true\n return "focused: " & name of p\n end if\n'
                ' try\n repeat with w in (every window of p)\n'
                f'  if (name of w as text) contains "{want}" then\n set frontmost of p to true\n perform action "AXRaise" of w\n'
                '  return "focused: " & (name of w as text)\n end if\n end repeat\n end try\n end repeat\n end tell\n return "none"')
        return text(r if r != "none" else f"no window matching '{a['title']}'", r == "none")
    if tool == "open_app":
        n = os.path.expanduser(str(a["name"]).strip())
        r = sh(["open", n] if os.path.exists(n) else ["open", "-a", n])
        return text(f"opened {n}" if r.returncode == 0 else f"could not open '{n}': {r.stderr.strip()}", r.returncode != 0)
    if tool == "run_shell":
        t = max(1, min(600, int(a.get("timeout", 120))))
        try:
            r = subprocess.run(["/bin/zsh", "-lc", a["command"]], capture_output=True, text=True, timeout=t, cwd=os.path.expanduser("~"))
            return text(f"exit {r.returncode}\n{r.stdout}" + (f"\n[stderr]\n{r.stderr}" if r.stderr else ""), r.returncode != 0)
        except subprocess.TimeoutExpired: return text(f"timed out after {t} s", True)
    return text(f"unknown tool {tool}", True)


def info():
    pw, ph = display()
    return {"screen": [int(pw), int(ph)], "hostname": socket.gethostname().split(".")[0], "user": os.environ.get("USER"),
            "agent": VERSION, "paused": os.path.exists(PAUSED), "permissions": perms()}


def enrol(cfg):
    if not cfg.get("key"): cfg["key"] = secrets.token_urlsafe(32); save_cfg(cfg)
    if not cfg.get("req"):
        _, r = http(cfg, "POST", "/hands/enroll", {"name": cfg["name"], "key": cfg["key"], "os": "macos"})
        cfg["req"] = {"id": r["id"], "secret": r["secret"]}; save_cfg(cfg); log(f"asked to join as {cfg['name']}")
    while True:
        try: _, r = http(cfg, "GET", "/hands/enroll/status?" + urllib.parse.urlencode(cfg["req"]))
        except urllib.error.HTTPError as e:
            if e.code == 404: cfg.pop("req"); save_cfg(cfg); return enrol(cfg)
            raise
        if r.get("state") == "approved": cfg["approved"] = True; cfg.pop("req"); save_cfg(cfg); log("approved"); return
        if r.get("state") == "rejected": log("the owner rejected this Mac"); time.sleep(3600); continue
        time.sleep(10)


def ask_perms():
    """Show macOS's own prompts for Screen Recording and Accessibility (for this python3, once)."""
    try: CG.CGRequestScreenCaptureAccess()
    except Exception: pass
    try:
        AX.AXIsProcessTrustedWithOptions.argtypes = [vp]; AX.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
        CF.CFDictionaryCreate.restype = vp
        CF.CFDictionaryCreate.argtypes = [vp, ctypes.POINTER(vp), ctypes.POINTER(vp), ctypes.c_long, vp, vp]
        key = vp.in_dll(AX, "kAXTrustedCheckOptionPrompt"); true = vp.in_dll(CF, "kCFBooleanTrue")
        AX.AXIsProcessTrustedWithOptions(CF.CFDictionaryCreate(None, (vp * 1)(key.value), (vp * 1)(true.value), 1, None, None))
    except Exception as e: log(f"could not show the Accessibility prompt: {e}")


def serve():
    cfg = load_cfg()
    if not cfg.get("hub"): log("not configured"); sys.exit(1)
    start = perms()
    if not all(start.values()): log(f"permissions at start: {start}; asking"); ask_perms()
    done = {}
    while True:
        now = perms()
        if start.get("screen_recording") is False and now.get("screen_recording"):
            log("Screen Recording allowed: restarting so macOS applies it"); sys.exit(0)    # launchd starts us again
        try:
            if not cfg.get("approved"): enrol(cfg)
            ts = int(time.time()); name = cfg["name"]
            q = urllib.parse.urlencode({"name": name, "ts": ts, "sig": sign(cfg["key"], "poll", name, ts), "info": json.dumps(info())})
            _, r = http(cfg, "GET", "/hands/agent/poll?" + q, timeout=40)
            for j in r.get("jobs", []):
                payload = j["payload"]
                if not hmac.compare_digest(sign(cfg["key"], "job", hashlib.sha384(payload.encode()).hexdigest(), name), j.get("sig", "")):
                    log("dropped a job with a bad signature"); continue
                job = json.loads(payload)
                if job["id"] in done or abs(time.time() - job["ts"]) > 300: continue
                done[job["id"]] = time.time()
                if os.path.exists(PAUSED): res = text("This Mac is PAUSED by its owner (Jarvis Hands).", True)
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
        except Exception as e:
            log(f"connection problem: {e}"); time.sleep(10)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        print(json.dumps(info()))
        try:
            d, w, h = shot(); print("screenshot", w, h, len(d), "bytes")
        except Exception as e: print("screenshot failed:", e)
    else: serve()
