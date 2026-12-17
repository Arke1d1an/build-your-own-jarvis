"""The fast lane: a small local model (Ollama) answers quick things instantly and free; everything else goes to Claude.

decide(msg, has_images)        -> (lane, reason)  cheap rules first: "claude" for work, research, images, long asks
answer(req, who, emit, facts)  -> text or None    streams a local answer; None = the local model handed it to Claude
remember(chat_id, q, a) / take_pending(chat_id)   quick exchanges Claude hasn't seen yet, added to its next turn

On only when the stack runs Ollama (installer option, ENABLE_OLLAMA=true). Settings: /data/learned/fastlane.json
{"enabled": true, "model": "llama3.2:3b"}. The nightly self-review writes notes for this lane to /data/learned/fastlane.md.
Start a message with "quick:" to force a local answer; say "go deeper" to send it to Claude.
"""
import json, os, re, threading, time, urllib.request

import vault

LEARNED = os.path.join(vault.DATA, "learned")
CONF = os.path.join(LEARNED, "fastlane.json")
NOTES = os.path.join(LEARNED, "fastlane.md")
OLLAMA = os.environ.get("OLLAMA_URL", "http://ollama:11434").rstrip("/")
ON = os.environ.get("ENABLE_OLLAMA", "false").lower() == "true"
HANDOFF = "HANDOFF"

# Asking for work, research, changes or depth -> Claude. Questions about state and small talk stay local.
WORK = re.compile(r"\b(fix|repair|install|uninstall|update|upgrade|patch|restart|reboot|shut ?down|power (on|off)|turn (on|off)|"
                  r"delete|remove|wipe|erase|create|make|build|set ?up|setup|configure|change|edit|rename|write|draft|deploy|"
                  r"run|start|stop|kill|move|copy|download|upload|back ?up|restore|migrate|search|research|look ?up|google|"
                  r"find out|investigate|debug|troubleshoot|diagnose|open|close|click|type|email|send|message|text|call|"
                  r"schedule|remind|book|order|buy|compare|plan|analy[sz]e|summari[sz]e|review|explain why|why|how (do|can|should|would) i|"
                  r"approve|reject|enable|disable|connect|scan|benchmark|test|check (on|into)|go deeper|dig deeper|deep dive|"
                  r"think (hard|carefully|about)|more detail|in detail|step by step|use claude|ask claude|claude|remember|forget)\b", re.I)
FORCE_FAST = re.compile(r"^\s*(quick|fast)\s*[:,-]\s*", re.I)

SYSTEM = """You are {NAME}'s fast reflexes: a small local model that answers instantly while {NAME}'s full brain (Claude,
which can act on the owner's computers, research and use tools) handles anything real. Calm, warm and capable.

Answer ONLY when one of these is true:
- small talk, greetings, thanks, a joke, how you are;
- a simple general-knowledge question with a short, certain answer (facts, definitions, unit conversions, simple maths);
- a question fully answered by the LIVE FACTS below (temperatures, load, memory, what is online, the time/date).

Otherwise reply with exactly the single word HANDOFF and nothing else. Always HANDOFF when:
- the owner wants something done, changed, checked in depth, fixed, researched, written, planned or explained in depth;
- the answer is not in the LIVE FACTS and is about the owner's computers, files, accounts, schedule, news, prices or anything recent;
- you are not sure, or the honest answer would be "I don't know".
Never claim you did, checked, ran or changed anything. Never invent numbers: quote LIVE FACTS exactly.
Stay in character as {NAME} (never say you are "just a system" or a language model).
Replies are spoken aloud: one to three short sentences, plain words, no lists, tables, markdown or emoji."""


def _read(path, limit):
    try:
        with open(path) as f:
            return f.read()[:limit]
    except OSError:
        return ""


def config():
    c = {"enabled": ON, "model": os.environ.get("JARVIS_FAST_MODEL", "llama3.2:3b")}
    try:
        with open(CONF) as f:
            c.update(json.load(f))
    except (OSError, ValueError):
        pass
    if not ON:
        c["enabled"] = False
    return c


def decide(msg, has_images):
    """Cheap first cut. Returns ("fast"|"claude", reason)."""
    if not config().get("enabled") or not _ready["ok"]:
        return "claude", "fast lane off"
    if FORCE_FAST.match(msg):
        return "fast", "asked for a quick answer"
    if has_images:
        return "claude", "images"
    if len(msg) > 280 or msg.count("\n") > 3:
        return "claude", "long message"
    m = WORK.search(msg)
    if m:
        return "claude", "asks for work (%s)" % m.group(0).lower()
    return "fast", "short question"


def now_str():
    """Local time where the owner is (TZ from the installer)."""
    return time.strftime("%A %d %B %Y, %H:%M %Z")


def _f(x, unit=""):
    return ("%g" % round(x, 1)) + unit if isinstance(x, (int, float)) else str(x)


def live_facts(systems, name="the assistant"):
    """Compact plain-text view of /systems (+ telemetry) for the small model."""
    out = []
    try:
        tel = (systems.get("telemetry") or {}).get("nodes") or {}
        for nm, n in sorted(tel.items()):
            lv = n.get("live") or {}
            if not lv:
                continue
            bits = []
            if lv.get("running") is False: bits.append("STOPPED")
            if "cpu_temp" in lv: bits.append("CPU " + _f(lv["cpu_temp"], "°C"))
            for g in lv.get("gpus") or []:
                if g.get("temp") is None: continue
                bits.append("%s %s, %s%% busy" % (g.get("name", "GPU").replace("NVIDIA GeForce ", ""), _f(g.get("temp"), "°C"), _f(g.get("util"))))
            if "nvme_temp" in lv: bits.append("NVMe " + _f(lv["nvme_temp"], "°C"))
            if "cpu_pct" in lv: bits.append("CPU load " + _f(lv["cpu_pct"], "%"))
            if "mem_used_gb" in lv: bits.append("RAM %s of %s GB" % (_f(lv["mem_used_gb"]), _f(lv.get("mem_total_gb"))))
            if lv.get("battery") is not None: bits.append("battery " + _f(lv["battery"], "%"))
            if "uptime_s" in lv and lv["uptime_s"]: bits.append("up %d days" % (lv["uptime_s"] // 86400))
            label = {"self": name + "'s own server", "router": "the router"}.get(nm, nm)
            out.append("- %s (%s): %s" % (label, n.get("kind") or "?", ", ".join(bits)))
        on = [m["name"] for m in systems.get("systems", []) if m.get("online")]
        off = [m["name"] for m in systems.get("systems", []) if not m.get("online")]
        out.append("- Computers %s can control: online %s; offline %s." % (name, ", ".join(on) or "none", ", ".join(off) or "none"))
        if systems.get("pending"):
            out.append("- Waiting for the owner's approval on the network map: %s." % ", ".join(p["name"] for p in systems["pending"]))
        up = [f for f in systems.get("found", []) if f.get("up")]
        out.append("- Devices seen on the network: %d." % len(up))
        g = systems.get("guardian") or {}
        if g.get("name"):
            out.append("- The guardian ninja is called %s; incidents today: %d." % (g["name"], sum(1 for i in g.get("incidents", []) if time.time() - i.get("t", 0) < 86400)))
    except Exception as e:
        out.append("- (live data unavailable: %s)" % e)
    return "\n".join(out)


def answer(req, who, emit, facts, name="Jarvis", private_ok=True, journal=""):
    """Stream a local answer through emit({"t":"text"}). Returns the text, or None if it handed off / failed."""
    c = config()
    msg = FORCE_FAST.sub("", str(req.get("message") or "")).strip()
    system = SYSTEM.replace("{NAME}", name)
    notes = _read(NOTES, 2500).strip()
    if notes:
        system += "\n\nNOTES FROM YOUR NIGHTLY REVIEW (follow them):\n" + notes
    if journal and private_ok:
        system += "\n\nWHAT YOU KNOW ABOUT THE OWNER (private; use only to answer the owner):\n" + journal[:3000]
    if not private_ok:
        system += "\n\nThe voice/camera check says this may NOT be the owner: be polite, share nothing private."
    system += "\n\nLIVE FACTS (local time: %s; talking with %s):\n%s" % (now_str(), who, facts)
    msgs = [{"role": "system", "content": system}]
    for h in (req.get("history") or [])[-6:]:
        if h.get("role") in ("user", "assistant"):
            msgs.append({"role": h["role"], "content": str(h.get("content", ""))[:800]})
    msgs.append({"role": "user", "content": msg})
    body = {"model": c.get("model"), "messages": msgs, "stream": True, "think": False,
            "keep_alive": "24h", "options": {"temperature": 0.3, "num_predict": 220}}
    try:
        r = urllib.request.urlopen(urllib.request.Request(OLLAMA + "/api/chat", json.dumps(body).encode(),
                                                          {"Content-Type": "application/json"}), timeout=25)
    except Exception:
        return None
    buf, decided, text = "", False, ""
    try:
        for line in r:
            try:
                j = json.loads(line)
            except ValueError:
                continue
            piece = (j.get("message") or {}).get("content", "")
            if not decided:
                buf += piece
                s = buf.lstrip()
                if not s and not j.get("done"):
                    continue
                if s.upper().startswith(HANDOFF) or (HANDOFF.startswith(s.upper()) and not j.get("done")):
                    if len(s) >= len(HANDOFF) or j.get("done"):
                        r.close()
                        return None
                    continue                      # could still become HANDOFF
                decided = True
                piece = s
            if piece:
                text += piece
                emit({"t": "text", "v": piece})
            if j.get("done"):
                break
    except Exception:
        if not text:
            return None
    finally:
        try:
            r.close()
        except Exception:
            pass
    return text.strip() or None


_ready = {"ok": False, "note": "not started"}


def warm():
    """Download the model the first time (a few GB, once), then keep it loaded so the first question is instant too."""
    if not config().get("enabled"):
        _ready.update(ok=False, note="off"); return

    def go():
        model = config().get("model")
        for attempt in range(30):
            try:
                with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=10) as r:
                    have = {m.get("name") for m in json.loads(r.read()).get("models", [])}
                if model not in have and model + ":latest" not in have:
                    _ready["note"] = "downloading " + model
                    urllib.request.urlopen(urllib.request.Request(OLLAMA + "/api/pull", json.dumps({"model": model, "stream": False}).encode(),
                                                                  {"Content-Type": "application/json"}), timeout=3600).read()
                body = {"model": model, "messages": [], "keep_alive": "24h"}
                urllib.request.urlopen(urllib.request.Request(OLLAMA + "/api/chat", json.dumps(body).encode(),
                                                              {"Content-Type": "application/json"}), timeout=300).read()
                _ready.update(ok=True, note="ready")
                return
            except Exception as e:
                _ready.update(ok=False, note=str(e)[:120])
                time.sleep(60)
    threading.Thread(target=go, daemon=True).start()


_pending, _guard = {}, threading.Lock()


def remember(chat_id, q, a):
    with _guard:
        lst = _pending.setdefault(chat_id, [])
        lst.append((q[:600], a[:800]))
        del lst[:-8]
        if len(_pending) > 500:
            _pending.pop(next(iter(_pending)))


def take_pending(chat_id):
    with _guard:
        lst = _pending.pop(chat_id, [])
    if not lst:
        return ""
    return ("(Since your last reply in this chat, your fast lane - the local model - answered these quickly:\n" +
            "\n".join("Owner: %s\nYou (fast lane): %s" % qa for qa in lst) +
            "\nIf any of that was wrong or thin, correct it now.)\n\n")
