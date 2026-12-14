#!/usr/bin/env python3
"""The journal: your assistant's long-term memory, shared by every device you use, encrypted at rest (see vault.py).

Every device (browser, desktop app, phone app) talks to the same assistant, so what is written here follows you
everywhere. The bridge puts a short digest of it into every chat; the assistant reads and writes it with MCP tools.

  journal.py mcp                          MCP server (stdio) for Claude Code: tools journal_*
  journal.py digest                       what the bridge adds to every chat
  journal.py list | search WORDS | add KIND TOPIC TEXT | forget ID | purge ID | export (plain JSON to stdout)
"""
import contextlib, fcntl, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import vault  # noqa: E402

DIR = os.path.join(vault.DATA, "memory")
FILE = os.path.join(DIR, "journal.enc")
KINDS = ("preference", "fact", "project", "device", "app", "decision", "todo", "event", "person")


@contextlib.contextmanager
def LOCK():
    """One writer at a time across processes (several chats can run at once, each with its own MCP server)."""
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    with open(os.path.join(DIR, ".lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def load():
    return vault.read_json(FILE, "journal", None) or {"v": 1, "next": 1, "entries": []}


def save(d):
    vault.write_json(FILE, "journal", d, keep=10)


def now():
    return time.strftime("%Y-%m-%d %H:%M")


def live(d):
    return [e for e in d["entries"] if not e.get("forgotten")]


def add(kind, topic, text, device="", pinned=False, source=""):
    kind = kind if kind in KINDS else "fact"
    with LOCK():
        d = load()
        e = {"id": d["next"], "at": now(), "kind": kind, "topic": topic.strip()[:80], "text": text.strip()[:2000],
             "device": device.strip()[:40], "pinned": bool(pinned), "source": source[:60]}
        d["next"] += 1
        d["entries"].append(e)
        save(d)
        return e


def update(i, text=None, pinned=None, topic=None):
    with LOCK():
        d = load()
        for e in d["entries"]:
            if e["id"] == int(i) and not e.get("forgotten"):
                if text:
                    e["text"] = text.strip()[:2000]
                if topic:
                    e["topic"] = topic.strip()[:80]
                if pinned is not None:
                    e["pinned"] = bool(pinned)
                e["updated"] = now()
                save(d)
                return e
    return None


def forget(i, purge=False):
    with LOCK():
        d = load()
        for e in d["entries"]:
            if e["id"] == int(i):
                if purge:
                    d["entries"].remove(e)
                else:
                    e["forgotten"] = now()
                save(d)
                return True
    return False


def search(q="", kind="", limit=20):
    words = [w.lower() for w in q.split() if w]
    hits = []
    for e in live(load()):
        if kind and e["kind"] != kind:
            continue
        hay = " ".join(str(e.get(k, "")) for k in ("topic", "text", "device", "kind")).lower()
        score = sum(hay.count(w) for w in words) if words else 1
        if score:
            hits.append((score, e["id"], e))
    hits.sort(key=lambda x: (-x[0], -x[1]))
    return [h[2] for h in hits[:limit]]


def fmt(e):
    return (f"#{e['id']} [{e['kind']}{', pinned' if e.get('pinned') else ''}] {e['topic']}: {e['text']}"
            + (f" (device: {e['device']})" if e.get("device") else "") + f" - {e.get('updated') or e['at']}")


def digest(limit_chars=6000):
    try:
        es = live(load())
    except Exception as e:
        return f"(journal unavailable: {e})"
    if not es:
        return "(the journal is empty)"
    pinned = [e for e in es if e.get("pinned")]
    rest = sorted((e for e in es if not e.get("pinned")), key=lambda e: e.get("updated") or e["at"], reverse=True)
    out, n = [], 0
    for e in pinned + rest:
        line = "- " + fmt(e)
        if n + len(line) > limit_chars:
            out.append(f"- ... {len(es) - len(out)} more: use journal_search")
            break
        out.append(line)
        n += len(line)
    return "\n".join(out)


# ------------------------------------------------------------------ MCP server (stdio, newline-delimited JSON-RPC)
TOOLS = [
    {"name": "journal_remember", "description": "Save something worth knowing in later chats and on other devices: an owner "
     "preference, a decision, a project's status, what runs where, app details, a to-do. One clear sentence or short paragraph. "
     "Never store passwords, keys or tokens.",
     "inputSchema": {"type": "object", "properties": {
         "kind": {"type": "string", "enum": list(KINDS)}, "topic": {"type": "string", "description": "short label"},
         "text": {"type": "string"}, "device": {"type": "string", "description": "computer it is about, if any"},
         "pinned": {"type": "boolean", "description": "always show in every chat (only for the most important things)"}},
         "required": ["kind", "topic", "text"]}},
    {"name": "journal_search", "description": "Search the journal (words; optional kind).",
     "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "kind": {"type": "string"},
                                                      "limit": {"type": "integer"}}}},
    {"name": "journal_update", "description": "Correct or extend an entry (by #id), or pin/unpin it. Prefer this over adding a duplicate.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "integer"}, "text": {"type": "string"},
                                                      "topic": {"type": "string"}, "pinned": {"type": "boolean"}},
                     "required": ["id"]}},
    {"name": "journal_forget", "description": "Mark an entry (by #id) as no longer true. It stops appearing; the owner can purge it for good.",
     "inputSchema": {"type": "object", "properties": {"id": {"type": "integer"}}, "required": ["id"]}},
]


def mcp_call(name, a):
    if name == "journal_remember":
        e = add(a.get("kind", "fact"), a.get("topic", ""), a.get("text", ""), a.get("device", ""), a.get("pinned", False), "chat")
        return f"saved #{e['id']}"
    if name == "journal_search":
        r = search(a.get("query", ""), a.get("kind", ""), int(a.get("limit", 20)))
        return "\n".join(fmt(e) for e in r) or "nothing found"
    if name == "journal_update":
        e = update(a["id"], a.get("text"), a.get("pinned"), a.get("topic"))
        return f"updated #{e['id']}" if e else "no such entry"
    if name == "journal_forget":
        return "forgotten" if forget(a["id"]) else "no such entry"
    raise ValueError("unknown tool")


def mcp():
    for line in sys.stdin:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        mid, method, p = msg.get("id"), msg.get("method"), msg.get("params") or {}
        if mid is None:
            continue
        try:
            if method == "initialize":
                res = {"protocolVersion": p.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                       "serverInfo": {"name": "journal", "version": "1.0"},
                       "instructions": "Your encrypted long-term memory, shared by all the owner's devices."}
            elif method == "tools/list":
                res = {"tools": TOOLS}
            elif method == "tools/call":
                try:
                    res = {"content": [{"type": "text", "text": mcp_call(p.get("name"), p.get("arguments") or {})}]}
                except Exception as e:
                    res = {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True}
            elif method == "ping":
                res = {}
            else:
                print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "no method"}}), flush=True)
                continue
            print(json.dumps({"jsonrpc": "2.0", "id": mid, "result": res}), flush=True)
        except Exception as e:
            print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}}), flush=True)


if __name__ == "__main__":
    c, a = (sys.argv[1] if len(sys.argv) > 1 else ""), sys.argv[2:]
    if c == "mcp":
        mcp()
    elif c == "digest":
        print(digest())
    elif c == "list":
        print("\n".join(fmt(e) for e in live(load())) or "(empty)")
    elif c == "search":
        print("\n".join(fmt(e) for e in search(" ".join(a))) or "nothing found")
    elif c == "add" and len(a) >= 3:
        print(fmt(add(a[0], a[1], " ".join(a[2:]), source="cli")))
    elif c == "forget" and a:
        print(forget(a[0]))
    elif c == "purge" and a:
        print(forget(a[0], purge=True))
    elif c == "export":
        print(json.dumps(load(), indent=1, ensure_ascii=False))
    else:
        print(__doc__)
