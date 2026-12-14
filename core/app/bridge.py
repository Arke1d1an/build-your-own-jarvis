#!/usr/bin/env python3
"""The assistant's bridge: Open WebUI chat <-> Claude Code, plus the HUD and the first-run setup page.

/chat   The brain: every chat message goes to a Claude Code agent session (one per Open WebUI chat),
        streamed back as NDJSON events (text, status, done). Claude plans, acts, uses helper agents.
/run    One-shot task endpoint.
/hud/*  The animated head shown in the chat window, its live status, Systems connected, and setup.

/chat and /run need the shared bridge token (only Open WebUI has it); /hud/* needs the signed-in Open WebUI user's
own token (checked against Open WebUI); setup and approvals need an admin (the owner).
"""
import base64, hashlib, hmac, json, os, re, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP)
import vault, brain, journal  # noqa: E402

DATA = vault.DATA
DIR = brain.WORKSPACE                          # Claude Code's working folder (handbook, helper agents, notes)
LOG = os.path.join(DATA, "actions.log")
HUD_DIR = os.path.join(APP, "hud")
INBOX = os.path.join(DATA, "inbox")
SESSIONS = os.path.join(DATA, "sessions.json")
PERSONA = os.path.join(DIR, "PERSONA.md")
CLAUDE = "claude"
OWUI = os.environ.get("JARVIS_OWUI_URL", "http://openwebui:8080")
HOST, PORT = "0.0.0.0", int(os.environ.get("JARVIS_BRIDGE_PORT", "8765"))
TIMEOUT = 45 * 60
MAX_OUT = 12000
MAX_PARALLEL = int(os.environ.get("JARVIS_MAX_PARALLEL", "3"))
TOKEN = os.environ["JARVIS_BRIDGE_TOKEN"]
busy = threading.Lock()                       # /run (one at a time)
slots = threading.BoundedSemaphore(MAX_PARALLEL)
chat_locks, chat_locks_guard = {}, threading.Lock()
sess_guard = threading.Lock()


def NAME():
    return brain.config().get("name") or "Jarvis"


def log(line):
    with open(LOG, "a") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line.replace("\n", " ")[:2000] + "\n")


def configured():
    return bool(vault.get_secret("anthropic_api_key"))


def claude_env():
    """Claude Code gets the owner's API key (decrypted from the vault) for the run only; it is never stored in plain."""
    env = {k: v for k, v in os.environ.items() if k != "JARVIS_BRIDGE_TOKEN"}
    return dict(env, ANTHROPIC_API_KEY=vault.get_secret("anthropic_api_key") or "", DISABLE_AUTOUPDATER="1")


# ---------------------------------------------------------------- live state for the head display
class Hud:
    def __init__(self):
        self.lock = threading.Lock()
        self.runs = {}        # run id -> {phase, kind, label, agents{tool_id: desc}, started}
        self.last = {"phase": "idle", "kind": "idle", "label": "", "at": time.time()}

    def start(self, rid):
        with self.lock:
            self.runs[rid] = {"phase": "think", "kind": "think", "label": "Thinking", "agents": {}, "started": time.time()}

    def set(self, rid, kind, label=None):
        with self.lock:
            r = self.runs.get(rid)
            if r:
                r["kind"] = kind
                if label is not None:
                    r["label"] = label[:90]

    def agent(self, rid, tool_id, desc=None):
        with self.lock:
            r = self.runs.get(rid)
            if not r:
                return
            if desc is None:
                r["agents"].pop(tool_id, None)
            else:
                r["agents"][tool_id] = desc[:60]

    def end(self, rid, ok):
        with self.lock:
            self.runs.pop(rid, None)
            self.last = {"phase": "done" if ok else "error", "kind": "done" if ok else "error",
                         "label": "Done" if ok else "Something went wrong", "at": time.time()}

    def snapshot(self):
        with self.lock:
            if self.runs:
                rid, r = max(self.runs.items(), key=lambda kv: kv[1]["started"])
                agents = [a for run in self.runs.values() for a in run["agents"].values()]
                return {"phase": "working", "kind": "agent" if agents and r["kind"] in ("think", "agent") else r["kind"],
                        "label": r["label"], "agents": agents[:8], "runs": len(self.runs),
                        "seconds": round(time.time() - r["started"])}
            d = dict(self.last)
            if time.time() - d["at"] > 4:
                d = {"phase": "idle", "kind": "idle", "label": ""}
            d.pop("at", None)
            d.update(agents=[], runs=0)
            return d


HUD = Hud()
_tok_cache = {}


def owui_user(auth):
    """The Open WebUI user for `auth` ('Bearer <token>'), or None. Cached for 2 minutes."""
    if not auth.startswith("Bearer ") or len(auth) > 4096:
        return None
    h = hashlib.sha384(auth.encode()).hexdigest()
    c = _tok_cache.get(h)
    if c and c[0] > time.time():
        return c[1]
    try:
        req = urllib.request.Request(OWUI + "/api/v1/auths/", headers={"Authorization": auth})
        with urllib.request.urlopen(req, timeout=5) as r:
            u = json.loads(r.read() or b"{}") if r.status == 200 else {}
    except Exception:
        u = {}
    if not u.get("id"):
        return None
    u = {"id": u.get("id"), "role": u.get("role"), "name": u.get("name")}
    if len(_tok_cache) > 200:
        _tok_cache.clear()
    _tok_cache[h] = (time.time() + 120, u)
    return u


HUB = "http://127.0.0.1:" + os.environ.get("JARVIS_HANDS_HUB_PORT", "8789")


def hub(path, body=None):
    """Ask the Hands hub (same container, local only) for the systems list, or to approve/reject/rescan."""
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(HUB + path, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read() or b"{}")


# ---------------------------------------------------------------- what a tool call looks like to the owner
def describe_tool(name, inp):
    inp = inp or {}
    if name in ("Task", "Agent"):
        who = inp.get("subagent_type") or "helper"
        return "agent", "Asking %s: %s" % (who, inp.get("description") or "a sub-task")
    if name == "Bash":
        cmd = inp.get("command", "")
        host = ""
        m = re.search(r"\bssh\b[^|;&]*?\s(?:\w+@)?([\w.-]+)(?:\s|$)", cmd)
        if m:
            host = m.group(1)
        label = inp.get("description") or (cmd.split("\n")[0][:70])
        return "shell", ("On %s: %s" % (host, label)) if host and host not in label else label
    if name in ("Read", "Grep", "Glob", "NotebookRead"):
        tgt = inp.get("file_path") or inp.get("pattern") or inp.get("path") or ""
        return "read", "Reading " + os.path.basename(str(tgt))[:60]
    if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return "write", "Writing " + os.path.basename(str(inp.get("file_path", "")))[:60]
    if name in ("WebSearch",):
        return "web", "Searching the web: " + str(inp.get("query", ""))[:60]
    if name in ("WebFetch",):
        return "web", "Reading a web page"
    if name in ("TodoWrite",):
        return "think", "Planning the steps"
    return "think", "Using " + name


# ---------------------------------------------------------------- sessions (one Claude Code session per chat)
def sessions_load():
    try:
        with open(SESSIONS) as f:
            return json.load(f)
    except Exception:
        return {}


def session_get(chat_id):
    with sess_guard:
        return sessions_load().get(chat_id)


def session_put(chat_id, sid):
    with sess_guard:
        s = sessions_load()
        s[chat_id] = sid
        if len(s) > 2000:
            s = dict(list(s.items())[-1500:])
        tmp = SESSIONS + ".tmp"
        with open(tmp, "w") as f:
            json.dump(s, f)
        os.replace(tmp, SESSIONS)


def save_images(images):
    paths = []
    os.makedirs(INBOX, exist_ok=True)
    for data_url in images[:6]:
        m = re.match(r"data:image/(png|jpe?g|webp|gif);base64,(.+)", data_url or "", re.S)
        if not m:
            continue
        p = os.path.join(INBOX, time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6] + "." + m.group(1).replace("jpeg", "jpg"))
        with open(p, "wb") as f:
            f.write(base64.b64decode(m.group(2)))
        paths.append(p)
    files = sorted((os.path.join(INBOX, x) for x in os.listdir(INBOX)), key=os.path.getmtime)
    for old in files[:-60]:
        try:
            os.remove(old)
        except OSError:
            pass
    return paths


# ---------------------------------------------------------------- memory + machines, added to every chat turn
def ago(x):
    return "never" if x is None else "%d min ago" % (x // 60) if x < 3600 else "%d h ago" % (x // 3600) if x < 86400 else "%d d ago" % (x // 86400)


def context_block():
    """The owner's encrypted journal (digest) and which of their computers are on right now. Never fails a chat."""
    parts = ["\n\n## Your journal (your encrypted long-term memory; the same on every device the owner uses)\n"
             "Use it. Save new durable facts with journal_remember, fix stale ones with journal_update/journal_forget, "
             "search with journal_search when something may be in it.\n" + journal.digest()]
    try:
        s = hub("/systems")
        on = ["%s (%s)%s" % (m["name"], m["os"], " PAUSED" if m.get("paused") else "") for m in s["systems"] if m["online"]]
        off = ["%s (last seen %s)" % (m["name"], ago(m.get("last_seen"))) for m in s["systems"] if not m["online"]]
        lab = [f["name"] or f["ip"] for f in s["found"] if not f.get("enrolled") and f["kind"] in ("vm", "lab")]
        parts.append("\n\n## The owner's computers right now (Hands)\nOnline, you can see and control: %s.\nOffline: %s.\n"
                     "On the network but not connected: %s." % (", ".join(on) or "none", ", ".join(off) or "none", ", ".join(lab) or "none"))
        if s["pending"]:
            parts.append("\nWaiting for the owner's approval in the HUD: %s." % ", ".join(p["name"] for p in s["pending"]))
    except Exception:
        pass
    return "".join(parts)


# ---------------------------------------------------------------- one chat turn
def chat_turn(req, emit):
    """Run one message through Claude Code; call emit(dict) for each event. Returns result dict."""
    chat_id = str(req.get("chat_id") or "default")[:120]
    msg = str(req.get("message") or "").strip()
    who = str(req.get("user") or "the owner")[:60]
    if not configured():
        emit({"t": "text", "v": "I'm not set up yet. The owner (the first account created here) sees a setup panel "
                                "after signing in: paste the Anthropic API key there, never in a chat."})
        return {"ok": False, "cost_usd": None}
    imgs = save_images(req.get("images") or [])
    if imgs:
        msg += "\n\n(The owner attached %d image(s): %s - look at them with the Read tool.)" % (len(imgs), ", ".join(imgs))
    sid = session_get(chat_id)
    history = req.get("history") or []
    if not sid and history:
        lines = ["%s: %s" % ("Owner" if h.get("role") == "user" else NAME(), str(h.get("content", ""))[:1500]) for h in history[-12:]]
        msg = "Earlier in this chat (for context):\n" + "\n".join(lines) + "\n\nNew message from the owner:\n" + msg
    persona = open(PERSONA).read() if os.path.exists(PERSONA) else ""
    persona += "\nYou are talking with %s. Local time on your server: %s." % (who, time.strftime("%A %d %B %Y, %H:%M %Z"))
    persona += context_block()
    c = brain.config()
    model, effort = c.get("model", brain.DEFAULT_MODEL), c.get("effort", "medium")

    def build(resume):
        cmd = [CLAUDE, "-p", msg, "--model", model, "--effort", effort, "--permission-mode", "bypassPermissions",
               "--output-format", "stream-json", "--verbose", "--include-partial-messages", "--append-system-prompt", persona]
        if resume:
            cmd += ["--resume", sid]
        else:
            cmd += ["--session-id", str(uuid.uuid4())]
        return cmd

    rid = uuid.uuid4().hex
    HUD.start(rid)
    log("CHAT  [%s] %s" % (chat_id[:8], msg[:400]))
    t0 = time.time()
    result = {"ok": False, "cost_usd": None}
    try:
        for attempt in (0, 1):
            resume = bool(sid) and attempt == 0
            errf = tempfile.TemporaryFile(mode="w+")
            proc = subprocess.Popen(build(resume), cwd=DIR, env=claude_env(), stdout=subprocess.PIPE,
                                    stderr=errf, text=True, bufsize=1)
            killer = threading.Timer(TIMEOUT, proc.kill)
            killer.start()
            got_text, after_tool, tool_names, started_any = False, False, {}, False
            try:
                for line in proc.stdout:
                    try:
                        ev = json.loads(line)
                    except ValueError:
                        continue
                    started_any = True
                    typ = ev.get("type")
                    top = ev.get("parent_tool_use_id") in (None, "")
                    if typ == "system" and ev.get("subtype") == "init" and ev.get("session_id"):
                        session_put(chat_id, ev["session_id"])
                    elif typ == "stream_event" and top:
                        e = ev.get("event", {})
                        if e.get("type") == "content_block_delta":
                            d = e.get("delta", {})
                            if d.get("type") == "text_delta" and d.get("text"):
                                txt = d["text"]
                                if after_tool and got_text:
                                    txt = "\n\n" + txt.lstrip()
                                after_tool, got_text = False, True
                                HUD.set(rid, "think", "Replying")
                                emit({"t": "text", "v": txt})
                            elif d.get("type") == "thinking_delta":
                                HUD.set(rid, "think", "Thinking")
                    elif typ == "assistant":
                        for b in (ev.get("message", {}).get("content") or []):
                            if b.get("type") != "tool_use":
                                continue
                            kind, label = describe_tool(b.get("name"), b.get("input"))
                            tool_names[b.get("id")] = b.get("name")
                            if b.get("name") in ("Task", "Agent"):
                                HUD.agent(rid, b.get("id"), (b.get("input") or {}).get("description") or "helper")
                            HUD.set(rid, kind, label)
                            if top:
                                after_tool = True
                                emit({"t": "status", "v": label, "kind": kind})
                    elif typ == "user":
                        for b in (ev.get("message", {}).get("content") or []):
                            if isinstance(b, dict) and b.get("type") == "tool_result":
                                if tool_names.get(b.get("tool_use_id")) in ("Task", "Agent"):
                                    HUD.agent(rid, b.get("tool_use_id"))
                                if top:
                                    HUD.set(rid, "think", "Thinking")
                    elif typ == "result":
                        result = {"ok": not ev.get("is_error"), "cost_usd": round(ev.get("total_cost_usd") or 0, 4),
                                  "seconds": round(time.time() - t0), "text": (ev.get("result") or "")[-MAX_OUT:]}
                        if not got_text and result["text"]:
                            emit({"t": "text", "v": result["text"]})
                            got_text = True
            except (BrokenPipeError, ConnectionError):
                proc.kill()
                raise
            finally:
                killer.cancel()
                proc.wait(timeout=30)
            if resume and not started_any:
                errf.seek(0); err = (errf.read() or "")[-300:]
                log("CHAT  resume failed (%s), starting a new session" % err.strip())
                sid = None
                continue
            if not started_any and proc.returncode:
                errf.seek(0); err = (errf.read() or "")[-600:]
                emit({"t": "text", "v": "I couldn't start my agent: " + err.strip()})
                result = {"ok": False, "cost_usd": None, "text": err}
            break
    finally:
        HUD.end(rid, result.get("ok"))
        log("CDONE [%s] ok=%s cost=$%s %ss :: %s" % (chat_id[:8], result.get("ok"), result.get("cost_usd"),
                                                     round(time.time() - t0), (result.get("text") or "")[:500]))
    return result


def run_claude(task):
    cmd = [CLAUDE, "-p", task, "--model", brain.config().get("model", brain.DEFAULT_MODEL),
           "--permission-mode", "bypassPermissions", "--output-format", "json"]
    t = time.time()
    try:
        p = subprocess.run(cmd, cwd=DIR, env=claude_env(), capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return {"ok": False, "result": "Timed out after %d minutes." % (TIMEOUT // 60)}
    try:
        j = json.loads(p.stdout)
        res = {"ok": not j.get("is_error"), "result": j.get("result", ""),
               "cost_usd": round(j.get("total_cost_usd", 0) or 0, 4), "seconds": round(time.time() - t)}
    except Exception:
        res = {"ok": p.returncode == 0, "result": (p.stdout or p.stderr)[-MAX_OUT:], "seconds": round(time.time() - t)}
    res["result"] = res["result"][-MAX_OUT:]
    return res


# ---------------------------------------------------------------- first-run setup (owner only)
def check_api_key(key):
    """Ask Anthropic whether the key works (lists models). Returns (ok, message)."""
    if not re.match(r"^sk-ant-[A-Za-z0-9_\-]{20,}$", key or ""):
        return False, "That doesn't look like an Anthropic API key (it starts with sk-ant-)."
    req = urllib.request.Request("https://api.anthropic.com/v1/models?limit=1",
                                 headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status == 200, "ok"
    except urllib.error.HTTPError as e:
        return False, "Anthropic refused the key (HTTP %d). Check it was copied completely." % e.code
    except Exception as e:
        return False, "Couldn't reach Anthropic to check the key: %s" % e


def setup_state():
    c = brain.config()
    return {"configured": configured(), "name": c.get("name"), "owner": c.get("owner"), "model": c.get("model"),
            "effort": c.get("effort"), "models": brain.MODELS, "voice": c.get("voice"), "voices": brain.VOICES,
            "public_url": os.environ.get("JARVIS_PUBLIC_URL", ""), "ssh_public_key": brain.ssh_public_key(),
            "version": brain.VERSION}


def do_setup(body, user):
    """Save the API key (encrypted), the name and the model, then (re)write the brain. Never logs the key."""
    changes = {}
    key = str(body.get("api_key") or "").strip()
    if key:
        ok, why = check_api_key(key)
        if not ok:
            return 400, {"ok": False, "message": why}
        vault.set_secret("anthropic_api_key", key)
        changes["api_key"] = "saved"
    elif not configured():
        return 400, {"ok": False, "message": "Paste your Anthropic API key to finish setup."}
    for k in ("name", "owner", "model", "effort", "voice"):
        v = str(body.get(k) or "").strip()
        if v:
            changes[k] = v
    first = not brain.config().get("setup_done")
    c = brain.update_config({k: v for k, v in changes.items() if k != "api_key"}, setup_done=True)
    brain.render()
    if first:
        brain.seed_journal(user.get("name"))
    log("SETUP by %s: %s" % (user.get("name"), ", ".join(sorted(changes)) or "no changes"))
    return 200, {"ok": True, "message": "%s is ready." % c.get("name"), "state": setup_state()}


# ---------------------------------------------------------------- HTTP
HUD_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".png": "image/png",
             ".svg": "image/svg+xml", ".py": "text/plain; charset=utf-8"}


def hud_file(name):
    """HUD files, with the assistant's name, voice and form of address filled in."""
    f = os.path.join(HUD_DIR, name)
    if not os.path.isfile(f):
        return None
    b = open(f, "rb").read()
    if name.endswith(".js"):
        c = brain.config()
        n = (c.get("name") or "Jarvis").replace("\\", "").replace("'", "")
        t = b.decode("utf-8")
        t = t.replace("JARVIS", n.upper())
        t = re.sub(r"Jarvis(?=[ '\\.,!?:)])", n, t)
        t = t.replace("bm_george", c.get("voice") or brain.DEFAULT_VOICE).replace("Testing, sir.", "Testing.")
        b = t.encode("utf-8")
    return b


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def _send(self, code, obj, ctype="application/json", extra=None):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)

    def _authed(self):
        return hmac.compare_digest(self.headers.get("Authorization", ""), "Bearer " + TOKEN)

    def _user(self):
        return owui_user(self.headers.get("Authorization", ""))

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        if n > 40 * 1024 * 1024:
            raise ValueError("too big")
        return json.loads(self.rfile.read(n))

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            return self._send(200, {"ok": True, "busy": busy.locked(), "runs": HUD.snapshot()["runs"], "configured": configured()})
        if path in ("/hud/status", "/hud/systems", "/hud/config", "/hud/setup", "/hud/owui/brain_pipe.py"):
            u = self._user()
            if not u:
                return self._send(401, {"phase": "signed-out", "error": "signed-out"})
            admin = u.get("role") == "admin"
            if path == "/hud/status":
                return self._send(200, HUD.snapshot())
            if path == "/hud/config":
                c = brain.config()
                return self._send(200, {"name": c.get("name"), "configured": configured(), "admin": admin,
                                        "voice": c.get("voice"), "setup_done": bool(c.get("setup_done"))})
            if path == "/hud/systems":
                try:
                    res = hub("/systems")
                except Exception:
                    return self._send(503, {"error": "The Hands hub is not running"})
                res["admin"] = admin
                if not admin:
                    res.pop("installers", None)
                return self._send(200, res)
            if not admin:
                return self._send(403, {"ok": False, "message": "Only the owner (admin) can do that."})
            if path == "/hud/setup":
                return self._send(200, setup_state())
            return self._send(200, open(os.path.join(APP, "owui", "brain_pipe.py"), "rb").read(), HUD_TYPES[".py"])
        if path.startswith("/hud/"):
            name = os.path.basename(path)
            ext = os.path.splitext(name)[1]
            if ext in (".js", ".css", ".png", ".svg"):
                b = hud_file(name)
                if b is not None:
                    return self._send(200, b, HUD_TYPES[ext])
        return self._send(404, {})

    def do_POST(self):
        if self.path in ("/hud/systems/approve", "/hud/systems/reject", "/hud/systems/rescan", "/hud/setup"):
            u = self._user()
            if not u or u.get("role") != "admin":
                log("REFUSED %s (not signed in as admin)" % self.path)
                return self._send(403, {"ok": False, "message": "Only the owner (admin) can do that."})
            try:
                body = self._body()
            except Exception:
                return self._send(400, {"ok": False, "message": "bad request"})
            if self.path == "/hud/setup":
                code, res = do_setup(body, u)
                return self._send(code, res)
            try:
                res = hub(self.path[len("/hud"):], {"name": str(body.get("name", ""))[:40]})
            except Exception as e:
                return self._send(503, {"ok": False, "message": "Hub unavailable: %s" % e})
            log("SYSTEMS %s %s by %s" % (self.path.rsplit("/", 1)[1], body.get("name", ""), u.get("name")))
            return self._send(200, res)
        if self.path not in ("/run", "/chat"):
            return self._send(404, {})
        if not self._authed():
            return self._send(401, {"ok": False, "result": "bad token"})
        try:
            body = self._body()
        except Exception:
            return self._send(400, {"ok": False, "result": "send JSON"})
        if self.path == "/chat":
            return self.chat(body)
        task = str(body.get("task", "")).strip()
        if not task:
            return self._send(400, {"ok": False, "result": "send JSON {\"task\": \"...\"}"})
        if not configured():
            return self._send(409, {"ok": False, "result": "Not set up yet: the owner must add the API key in the setup panel."})
        if not busy.acquire(blocking=False):
            return self._send(409, {"ok": False, "result": "Already working on another task. Try again when it finishes."})
        rid = uuid.uuid4().hex
        HUD.start(rid)
        HUD.set(rid, "shell", "Working on a task")
        ok = False
        try:
            log("TASK  " + task)
            res = run_claude(task)
            ok = res.get("ok")
            log("DONE  ok=%s cost=$%s %ss :: %s" % (res.get("ok"), res.get("cost_usd"), res.get("seconds"), res["result"][:600]))
            self._send(200, res)
        finally:
            HUD.end(rid, ok)
            busy.release()

    def chat(self, body):
        chat_id = str(body.get("chat_id") or "default")
        with chat_locks_guard:
            lk = chat_locks.setdefault(chat_id, threading.Lock())
        if not lk.acquire(blocking=False):
            return self._send(409, {"t": "text", "v": "I'm still working on your last message in this chat - give me a moment."})
        if not slots.acquire(blocking=False):
            lk.release()
            return self._send(429, {"t": "text", "v": "I'm already busy with %d conversations. Try again shortly." % MAX_PARALLEL})
        try:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            def emit(ev):
                self.wfile.write((json.dumps(ev) + "\n").encode())
                self.wfile.flush()

            try:
                res = chat_turn(body, emit)
                emit({"t": "done", "ok": res.get("ok"), "cost_usd": res.get("cost_usd"), "seconds": res.get("seconds")})
            except (BrokenPipeError, ConnectionError):
                log("CHAT  stopped by the owner (connection closed)")
        finally:
            slots.release()
            lk.release()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    brain.render()
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()
