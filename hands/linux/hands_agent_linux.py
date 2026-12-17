#!/usr/bin/env python3
"""Jarvis Hands agent for Linux (CachyOS/Arch, Ubuntu/Debian, Fedora...; Python 3 standard library only).

Lets the owner's Jarvis see and control this computer as the signed-in user (never root). It connects OUT to the
Jarvis Hands hub (https://<jarvis>/hands/*), long-polls for work and signs every message with this computer's own
secret (HMAC-SHA-384). The hub's HTTPS certificate is pinned to Jarvis's own root (ca.pem). The computer only gets in
after the owner approves it (Jarvis map > WAITING FOR YOUR OK > APPROVE).

Desktop control uses whatever this desktop has (nothing is installed for you):
  screenshots  spectacle (KDE) / grim (Sway, Hyprland) / gnome-screenshot / import or scrot (X11)
  mouse, keys  xdotool on X11; ydotool on Wayland (needs its ydotoold service running)
run_shell, temperatures, updates and power work without any of them.
Pause: create a file named PAUSED next to config.json. Uninstall: bash uninstall.sh in this folder.
"""
import base64, glob, hashlib, hmac, json, os, re, secrets, shutil, socket, ssl, struct, subprocess, sys, tempfile, time
import urllib.error, urllib.parse, urllib.request

VERSION = "py-linux-1.0"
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


# ------------------------------------------------------------------ desktop session
def session_env():
    """The signed-in desktop's environment, also when systemd started us before the desktop told it."""
    e = dict(os.environ); uid = os.getuid(); rt = e.get("XDG_RUNTIME_DIR") or f"/run/user/{uid}"
    e["XDG_RUNTIME_DIR"] = rt
    e.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={rt}/bus")
    if not e.get("WAYLAND_DISPLAY"):
        socks = sorted(p for p in glob.glob(os.path.join(rt, "wayland-*")) if not p.endswith(".lock"))
        if socks: e["WAYLAND_DISPLAY"] = os.path.basename(socks[0])
    if not e.get("DISPLAY"):
        xs = sorted(glob.glob("/tmp/.X11-unix/X*"))
        if xs: e["DISPLAY"] = ":" + xs[0].rsplit("X", 1)[1]
    if not e.get("XDG_SESSION_TYPE"): e["XDG_SESSION_TYPE"] = "wayland" if e.get("WAYLAND_DISPLAY") else "x11" if e.get("DISPLAY") else "tty"
    if not e.get("XDG_CURRENT_DESKTOP"):
        for proc, de in (("plasmashell", "KDE"), ("gnome-shell", "GNOME"), ("Hyprland", "Hyprland"), ("sway", "sway"), ("xfce4-session", "XFCE")):
            if subprocess.run(["pgrep", "-u", str(uid), "-x", proc], capture_output=True).returncode == 0: e["XDG_CURRENT_DESKTOP"] = de; break
    return e


def wayland(): return session_env()["XDG_SESSION_TYPE"] == "wayland"
def has(x): return shutil.which(x) is not None


def sh(cmd, timeout=30, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=session_env(), **kw)


def png_size(b):
    if b[:8] != b"\x89PNG\r\n\x1a\n": raise RuntimeError("not a PNG")
    return struct.unpack(">II", b[16:24])


SCREEN = {"w": None, "h": None}
SCALE = {"k": 1.0}


def screen_size():
    if SCREEN["w"]: return SCREEN["w"], SCREEN["h"]
    if not wayland() and has("xdpyinfo"):
        m = re.search(r"dimensions:\s+(\d+)x(\d+)", sh(["xdpyinfo"]).stdout)
        if m: SCREEN.update(w=int(m.group(1)), h=int(m.group(2))); return SCREEN["w"], SCREEN["h"]
    for f in glob.glob("/sys/class/drm/card*-*/modes"):
        try:
            if open(os.path.join(os.path.dirname(f), "status")).read().strip() == "connected":
                m = re.match(r"(\d+)x(\d+)", open(f).readline())
                if m: SCREEN.update(w=int(m.group(1)), h=int(m.group(2))); break
        except OSError: pass
    return SCREEN["w"], SCREEN["h"]


def grabbers(path, region=None):
    e = session_env(); de = e.get("XDG_CURRENT_DESKTOP", "").lower(); out = []
    if e["XDG_SESSION_TYPE"] == "wayland":
        if has("spectacle") and "kde" in de: out.append(["spectacle", "-b", "-n", "-f", "-o", path])
        if has("grim"): out.append(["grim", path])
        if has("gnome-screenshot"): out.append(["gnome-screenshot", "-f", path])
        if has("spectacle"): out.append(["spectacle", "-b", "-n", "-f", "-o", path])
    else:
        if has("import"): out.append(["import", "-window", "root", path])
        if has("scrot"): out.append(["scrot", "-o", path])
        if has("gnome-screenshot"): out.append(["gnome-screenshot", "-f", path])
        if has("spectacle"): out.append(["spectacle", "-b", "-n", "-f", "-o", path])
    return out


def shrink(path, w, region=None):
    """Crop to region and/or shrink to MAX_W with ImageMagick or ffmpeg if either is installed; else leave as is."""
    tool = shutil.which("magick") or shutil.which("convert")
    if tool:
        args = [tool, path]
        if region: args += ["-crop", "%dx%d+%d+%d" % (region[2], region[3], region[0], region[1]), "+repage"]
        if not region and w > MAX_W: args += ["-resize", f"{MAX_W}x"]
        if len(args) > 2: sh(args + [path], 60)
    elif has("ffmpeg"):
        vf = ("crop=%d:%d:%d:%d" % (region[2], region[3], region[0], region[1])) if region else (f"scale={MAX_W}:-1" if w > MAX_W else "")
        if vf:
            tmp = path + ".s.png"; sh(["ffmpeg", "-loglevel", "error", "-y", "-i", path, "-vf", vf, tmp], 60)
            if os.path.exists(tmp) and os.path.getsize(tmp): os.replace(tmp, path)


def shot(region=None):
    """PNG of the screen (or region in screen pixels), shrunk to <= MAX_W wide when a resizer exists. (png, w, h, full_w)."""
    fd, path = tempfile.mkstemp(suffix=".png"); os.close(fd)
    try:
        tried = []
        for cmd in grabbers(path):
            try: os.remove(path)
            except OSError: pass
            r = sh(cmd, 30); tried.append(cmd[0])
            if os.path.exists(path) and os.path.getsize(path) > 100: break
        else:
            raise RuntimeError("no screenshot: install one of spectacle (KDE), grim (Sway/Hyprland), gnome-screenshot, or imagemagick/scrot (X11)"
                               + (f"; tried {', '.join(tried)}" if tried else ""))
        fw, fh = png_size(open(path, "rb").read(32)); SCREEN.update(w=fw, h=fh)
        shrink(path, fw, region)
        data = open(path, "rb").read(); w, h = png_size(data)
        return data, w, h, fw
    finally:
        try: os.remove(path)
        except OSError: pass


def img(data, note):
    return {"content": [{"type": "image", "data": base64.b64encode(data).decode(), "mimeType": "image/png"}, {"type": "text", "text": note}]}


def text(t, err=False):
    r = {"content": [{"type": "text", "text": str(t)[-30000:]}]}
    if err: r["isError"] = True
    return r


# ------------------------------------------------------------------ mouse and keyboard
# evdev key codes for ydotool (Wayland); xdotool takes X key names.
EV = {"esc": 1, "escape": 1, "1": 2, "2": 3, "3": 4, "4": 5, "5": 6, "6": 7, "7": 8, "8": 9, "9": 10, "0": 11, "-": 12, "minus": 12,
      "=": 13, "plus": 13, "backspace": 14, "tab": 15, "q": 16, "w": 17, "e": 18, "r": 19, "t": 20, "y": 21, "u": 22, "i": 23, "o": 24,
      "p": 25, "[": 26, "]": 27, "enter": 28, "return": 28, "ctrl": 29, "control": 29, "a": 30, "s": 31, "d": 32, "f": 33, "g": 34,
      "h": 35, "j": 36, "k": 37, "l": 38, ";": 39, "'": 40, "`": 41, "shift": 42, "\\": 43, "z": 44, "x": 45, "c": 46, "v": 47, "b": 48,
      "n": 49, "m": 50, ",": 51, "comma": 51, ".": 52, "period": 52, "/": 53, "alt": 56, "space": 57, "capslock": 58, "f1": 59, "f2": 60,
      "f3": 61, "f4": 62, "f5": 63, "f6": 64, "f7": 65, "f8": 66, "f9": 67, "f10": 68, "f11": 87, "f12": 88, "home": 102, "up": 103,
      "pageup": 104, "left": 105, "right": 106, "end": 107, "down": 108, "pagedown": 109, "insert": 110, "delete": 111, "del": 111,
      "forwarddelete": 111, "mute": 113, "volumedown": 114, "volumeup": 115, "super": 125, "meta": 125, "win": 125, "cmd": 125, "command": 125}
XK = {"esc": "Escape", "escape": "Escape", "enter": "Return", "return": "Return", "backspace": "BackSpace", "tab": "Tab", "space": "space",
      "delete": "Delete", "del": "Delete", "forwarddelete": "Delete", "home": "Home", "end": "End", "pageup": "Prior", "pagedown": "Next",
      "left": "Left", "right": "Right", "up": "Up", "down": "Down", "ctrl": "ctrl", "control": "ctrl", "shift": "shift", "alt": "alt",
      "super": "super", "meta": "super", "win": "super", "cmd": "super", "command": "super", "minus": "minus", "plus": "plus", "comma": "comma",
      "period": "period", "mute": "XF86AudioMute", "volumeup": "XF86AudioRaiseVolume", "volumedown": "XF86AudioLowerVolume",
      "-": "minus", "=": "equal", "[": "bracketleft", "]": "bracketright", ";": "semicolon", "'": "apostrophe", "`": "grave",
      "\\": "backslash", ",": "comma", ".": "period", "/": "slash"}
BTN = {"left": ("1", 0x00), "right": ("3", 0x01), "middle": ("2", 0x02)}


def input_tool():
    if not wayland() and has("xdotool"): return "xdotool"
    if has("ydotool"): return "ydotool"
    if has("xdotool") and session_env().get("DISPLAY"): return "xdotool"      # XWayland: only reaches X11 windows
    return None


def need_input():
    t = input_tool()
    if not t:
        raise RuntimeError("no mouse/keyboard tool: on Wayland install ydotool and start its service (CachyOS/Arch: sudo pacman -S ydotool; "
                           "systemctl --user enable --now ydotool), on X11 install xdotool")
    return t


def run(cmd):
    r = sh(cmd, 30)
    if r.returncode != 0: raise RuntimeError((r.stderr or r.stdout or "failed").strip()[:300])
    return r


def to_px(x, y):
    k = SCALE["k"]; return int(round(float(x) * k)), int(round(float(y) * k))


def move(x, y):
    t = need_input()
    if t == "xdotool": run(["xdotool", "mousemove", "--sync", str(x), str(y)])
    else:
        run(["ydotool", "mousemove", "--absolute", "-x", "0", "-y", "0"])        # some ydotool builds ignore absolute scaling
        run(["ydotool", "mousemove", "--absolute", "-x", str(x), "-y", str(y)])


def combo_parts(combo):
    parts = [p for p in combo.replace(" ", "").split("+") if p]
    if not parts: raise ValueError("empty key combo")
    return [p.lower() if len(p) > 1 else p for p in parts]


def press_combo(combo):
    parts = combo_parts(combo); t = need_input()
    if t == "xdotool":
        run(["xdotool", "key", "--clearmodifiers", "+".join(XK.get(p.lower(), p) for p in parts)])
    else:
        codes = []
        for p in parts:
            c = EV.get(p.lower())
            if c is None: raise ValueError(f"unknown key '{p}'")
            codes.append(c)
        run(["ydotool", "key"] + [f"{c}:1" for c in codes] + [f"{c}:0" for c in reversed(codes)])


def click(x, y, button="left", count=1, mods=""):
    t = need_input(); move(x, y); time.sleep(0.05)
    ms = [m.lower() for m in (mods or "").split("+") if m]
    if t == "xdotool":
        cmd = ["xdotool"]
        for m in ms: cmd += ["keydown", XK.get(m, m)]
        cmd += ["click", "--repeat", str(count), "--delay", "80", BTN.get(button, BTN["left"])[0]]
        for m in reversed(ms): cmd += ["keyup", XK.get(m, m)]
        run(cmd)
    else:
        for m in ms: run(["ydotool", "key", f"{EV[m]}:1"])
        b = BTN.get(button, BTN["left"])[1]
        run(["ydotool", "click", "--repeat", str(count), "--next-delay", "80", hex(0xC0 | b)])
        for m in reversed(ms): run(["ydotool", "key", f"{EV[m]}:0"])


def drag(x1, y1, x2, y2, button="left"):
    t = need_input(); move(x1, y1)
    if t == "xdotool":
        b = BTN.get(button, BTN["left"])[0]
        run(["xdotool", "mousedown", b]); time.sleep(0.05)
        for i in range(1, 21): run(["xdotool", "mousemove", str(x1 + (x2 - x1) * i // 20), str(y1 + (y2 - y1) * i // 20)]); time.sleep(0.01)
        run(["xdotool", "mouseup", b])
    else:
        b = BTN.get(button, BTN["left"])[1]
        run(["ydotool", "click", hex(0x40 | b)])
        for i in range(1, 21): run(["ydotool", "mousemove", "--absolute", "-x", str(x1 + (x2 - x1) * i // 20), "-y", str(y1 + (y2 - y1) * i // 20)])
        run(["ydotool", "click", hex(0x80 | b)])


def scroll(x, y, amount):
    t = need_input(); move(x, y); n = int(amount)
    if t == "xdotool": run(["xdotool", "click", "--repeat", str(abs(n) * 3), "5" if n > 0 else "4"])
    else: run(["ydotool", "mousemove", "--wheel", "-x", "0", "-y", str(-n * 3)])


def type_text(s):
    t = need_input()
    if t == "xdotool": run(["xdotool", "type", "--delay", "8", "--", s])
    else: run(["ydotool", "type", "--key-delay", "8", "--", s])


# ------------------------------------------------------------------ windows and apps
def list_windows():
    e = session_env(); de = e.get("XDG_CURRENT_DESKTOP", "").lower()
    if has("wmctrl") and not wayland():
        return sh(["wmctrl", "-l"]).stdout.strip()
    if "hyprland" in de and has("hyprctl"):
        j = json.loads(sh(["hyprctl", "clients", "-j"]).stdout or "[]"); return "\n".join(f"{c.get('class')}: {c.get('title')}" for c in j)
    if "sway" in de and has("swaymsg"):
        out = []
        def walk(n):
            if n.get("pid") and n.get("name"): out.append(f"{n.get('app_id') or (n.get('window_properties') or {}).get('class')}: {n['name']}")
            for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c)
        walk(json.loads(sh(["swaymsg", "-t", "get_tree"]).stdout or "{}")); return "\n".join(out)
    if has("xdotool") and e.get("DISPLAY"):
        ids = sh(["xdotool", "search", "--onlyvisible", "--name", "."]).stdout.split()
        return "\n".join(sh(["xdotool", "getwindowname", i]).stdout.strip() for i in ids[:80])
    # fall back to apps with a window: processes that have a desktop file name we can show
    r = sh(["ps", "-u", str(os.getuid()), "-o", "comm="]).stdout.split()
    return "Window titles aren't available on this Wayland desktop. Running programs: " + ", ".join(sorted(set(r))[:120])


def focus_window(title):
    e = session_env(); de = e.get("XDG_CURRENT_DESKTOP", "").lower()
    if has("wmctrl") and not wayland():
        r = sh(["wmctrl", "-a", title]); return r.returncode == 0
    if "hyprland" in de and has("hyprctl"):
        return "ok" in sh(["hyprctl", "dispatch", "focuswindow", "title:" + re.escape(title)]).stdout
    if "sway" in de and has("swaymsg"):
        return sh(["swaymsg", '[title="(?i)%s"] focus' % re.escape(title).replace('"', '')]).returncode == 0
    if has("xdotool") and e.get("DISPLAY"):
        ids = sh(["xdotool", "search", "--onlyvisible", "--name", re.escape(title)]).stdout.split()
        if ids: return sh(["xdotool", "windowactivate", ids[-1]]).returncode == 0
    return False


def open_app(name):
    n = os.path.expanduser(str(name).strip()); env = session_env()
    if os.path.exists(n) and has("xdg-open"): cmd = ["xdg-open", n]
    elif re.match(r"^[a-z][a-z0-9+.-]*://", n) and has("xdg-open"): cmd = ["xdg-open", n]
    else:
        desk = None
        for d in [os.path.expanduser("~/.local/share/applications"), "/usr/share/applications", "/var/lib/flatpak/exports/share/applications",
                  os.path.expanduser("~/.local/share/flatpak/exports/share/applications")]:
            for f in glob.glob(os.path.join(d, "*.desktop")):
                base = os.path.basename(f)[:-8]
                try: nm = re.search(r"^Name=(.*)$", open(f, errors="ignore").read(), re.M)
                except OSError: nm = None
                if n.lower() in (base.lower(), (nm.group(1).lower() if nm else "")): desk = base; break
            if desk: break
        if desk and has("gtk-launch"): cmd = ["gtk-launch", desk]
        elif desk and has("kioclient"): cmd = ["kioclient", "exec", desk + ".desktop"]
        elif shutil.which(n): cmd = [n]
        else: return False, f"no app called '{name}'"
    subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return True, " ".join(cmd)


# ------------------------------------------------------------------ tools
def os_name():
    try:
        rel = dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', open("/etc/os-release").read(), re.M))
        return f"{rel.get('PRETTY_NAME') or rel.get('NAME', 'Linux')} (kernel {os.uname().release})"
    except OSError: return "Linux " + os.uname().release


def caps():
    e = session_env()
    return {"session": e["XDG_SESSION_TYPE"], "desktop": e.get("XDG_CURRENT_DESKTOP") or "?", "input": input_tool(),
            "screenshot": (grabbers("/tmp/x.png") or [[None]])[0][0]}


def run_tool(tool, a):
    if tool == "info":
        w, h = screen_size()
        return text(json.dumps({"name": socket.gethostname().split(".")[0], "os": os_name(), "screen": [w, h], "user": os.environ.get("USER"),
                                "shell": "bash", "agent": VERSION, "desktop": caps(), "paused": os.path.exists(PAUSED),
                                "keys": "use ctrl+... for shortcuts, super for the Windows/Meta key"}))
    if tool == "wait":
        time.sleep(max(0, min(30, float(a.get("seconds", 1))))); return text("waited")
    if tool == "screenshot":
        data, w, h, fw = shot(); SCALE["k"] = fw / w
        return img(data, f"Screen {fw}x{SCREEN['h']} pixels, image {w}x{h}. Coordinates are in this image.")
    if tool == "zoom":
        x0, y0 = to_px(a["x0"], a["y0"]); x1, y1 = to_px(a["x1"], a["y1"])
        x0, x1 = sorted((x0, x1)); y0, y1 = sorted((y0, y1))
        data, w, h, _ = shot((x0, y0, max(1, x1 - x0), max(1, y1 - y0)))
        return img(data, f"Region ({a['x0']},{a['y0']})-({a['x1']},{a['y1']})" + ("" if w == x1 - x0 else " (full screen: no image tool to crop)"))
    if tool in ("click", "move"):
        x, y = to_px(a["x"], a["y"])
        if tool == "move": move(x, y); return text(f"moved to ({a['x']},{a['y']})")
        n = max(1, min(3, int(a.get("count", 1))))
        click(x, y, a.get("button", "left"), n, a.get("modifiers") or ""); return text(f"clicked {a.get('button', 'left')} x{n} at ({a['x']},{a['y']})")
    if tool == "drag":
        x1, y1 = to_px(a["x1"], a["y1"]); x2, y2 = to_px(a["x2"], a["y2"]); drag(x1, y1, x2, y2, a.get("button") or "left"); return text("dragged")
    if tool == "scroll":
        x, y = to_px(a["x"], a["y"]); scroll(x, y, a["amount"]); return text(f"scrolled {a['amount']}")
    if tool == "type_text":
        type_text(str(a["text"])); return text(f"typed {len(a['text'])} characters")
    if tool == "key":
        for _ in range(max(1, min(50, int(a.get("repeat", 1))))): press_combo(a["combo"]); time.sleep(0.04)
        return text(f"pressed {a['combo']}")
    if tool == "list_windows":
        return text(list_windows() or "no windows")
    if tool == "focus_window":
        ok = focus_window(str(a["title"])); return text(("focused: " if ok else "no window matching or not supported here: ") + str(a["title"]), not ok)
    if tool == "open_app":
        ok, how = open_app(a["name"]); return text(("opened: " if ok else "could not open: ") + how, not ok)
    if tool == "run_shell":
        t = max(1, min(600, int(a.get("timeout", 120))))
        try:
            r = subprocess.run(["/bin/bash", "-lc", a["command"]], capture_output=True, text=True, timeout=t, cwd=os.path.expanduser("~"),
                               env=session_env(), stdin=subprocess.DEVNULL)
            return text(f"exit {r.returncode}\n{r.stdout}" + (f"\n[stderr]\n{r.stderr}" if r.stderr else ""), r.returncode != 0)
        except subprocess.TimeoutExpired: return text(f"timed out after {t} s", True)
    return text(f"unknown tool {tool}", True)


def info():
    w, h = screen_size()
    return {"screen": [w, h] if w else None, "hostname": socket.gethostname().split(".")[0], "user": os.environ.get("USER"),
            "agent": VERSION, "paused": os.path.exists(PAUSED), "desktop": caps()}


def enrol(cfg):
    if not cfg.get("key"): cfg["key"] = secrets.token_urlsafe(32); save_cfg(cfg)
    if not cfg.get("req"):
        _, r = http(cfg, "POST", "/hands/enroll", {"name": cfg["name"], "key": cfg["key"], "os": "linux"})
        cfg["req"] = {"id": r["id"], "secret": r["secret"]}; save_cfg(cfg); log(f"asked to join as {cfg['name']}")
    while True:
        try: _, r = http(cfg, "GET", "/hands/enroll/status?" + urllib.parse.urlencode(cfg["req"]))
        except urllib.error.HTTPError as e:
            if e.code == 404: cfg.pop("req"); save_cfg(cfg); return enrol(cfg)
            raise
        if r.get("state") == "approved": cfg["approved"] = True; cfg.pop("req"); save_cfg(cfg); log("approved"); return
        if r.get("state") == "rejected": log("the owner rejected this computer"); time.sleep(3600); continue
        time.sleep(10)


def serve():
    cfg = load_cfg()
    if not cfg.get("hub"): log("not configured"); sys.exit(1)
    log(f"started {VERSION}: {json.dumps(caps())}")
    done = {}
    while True:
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
        except Exception as e:
            log(f"connection problem: {e}"); time.sleep(10)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        print(json.dumps(info()))
        try:
            d, w, h, fw = shot(); print("screenshot", w, h, len(d), "bytes")
        except Exception as e: print("screenshot:", e)
        print("input tool:", input_tool() or "none (install ydotool on Wayland or xdotool on X11)")
    else: serve()
