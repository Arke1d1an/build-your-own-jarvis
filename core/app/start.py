#!/usr/bin/env python3
"""Starts the core container: prepares /data, registers the assistant's tools with Claude Code, then runs the Hands
hub and the bridge, restarting either one if it stops. Also runs the nightly self-review at the chosen hour."""
import json, os, signal, subprocess, sys, time

APP = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP)
import vault, brain, hands_hub  # noqa: E402

PROCS = {}


def sh(*cmd):
    return subprocess.run(list(cmd), capture_output=True, text=True, timeout=60)


def register_tools():
    """journal (encrypted memory) and pc (Hands) as user-level MCP servers for Claude Code."""
    hands_hub.save(hands_hub.load())                 # first start: creates the hub token and saves it...
    token = hands_hub.load()["hub_token"]            # ...so this is the same token the hub will check
    for name in ("journal", "pc"):
        sh("claude", "mcp", "remove", "-s", "user", name)
    r1 = sh("claude", "mcp", "add", "-s", "user", "journal", "--", sys.executable, os.path.join(APP, "journal.py"), "mcp")
    r2 = sh("claude", "mcp", "add", "-s", "user", "--transport", "http", "pc", "http://127.0.0.1:8789/mcp",
            "--header", "Authorization: Bearer " + token)
    for r in (r1, r2):
        if r.returncode:
            print("tool registration problem:", (r.stderr or r.stdout).strip()[:300], flush=True)
    # The workspace is the assistant's own folder: mark it trusted so Claude Code loads its project settings.
    cfg_path = os.path.join(os.environ.get("HOME", "/data/home"), ".claude.json")
    try:
        cfg = json.load(open(cfg_path)) if os.path.exists(cfg_path) else {}
        proj = cfg.setdefault("projects", {}).setdefault(brain.WORKSPACE, {})
        proj["hasTrustDialogAccepted"] = True
        json.dump(cfg, open(cfg_path, "w"), indent=1)
    except Exception as e:
        print("could not mark the workspace trusted:", e, flush=True)


def start(name, args):
    PROCS[name] = subprocess.Popen([sys.executable] + args, cwd=APP)
    print(f"started {name} (pid {PROCS[name].pid})", flush=True)


def stop(*_):
    for p in PROCS.values():
        p.terminate()
    sys.exit(0)


if __name__ == "__main__":
    os.makedirs(vault.DATA, exist_ok=True)
    vault.key_for("check")                 # creates the master key on first start
    brain.ssh_public_key()                 # creates the assistant's SSH key on first start
    brain.render()
    register_tools()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    start("hands", [os.path.join(APP, "hands_hub.py"), "serve"])
    start("bridge", [os.path.join(APP, "bridge.py")])
    print("%s's core is running (Build Your Own Jarvis %s)" % (brain.config()["name"], brain.VERSION), flush=True)
    import reflect
    review = None
    while True:
        time.sleep(5)
        try:
            if (review is None or review.poll() is not None) and reflect.due():
                review = subprocess.Popen([sys.executable, os.path.join(APP, "reflect.py"), "run"], cwd=APP)
                print("nightly self-review started", flush=True)
        except Exception as e:
            print("self-review problem:", e, flush=True)
        for name, p in list(PROCS.items()):
            if p.poll() is not None:
                print(f"{name} stopped (code {p.returncode}); restarting", flush=True)
                time.sleep(2)
                start(name, [os.path.join(APP, "hands_hub.py"), "serve"] if name == "hands" else [os.path.join(APP, "bridge.py")])
