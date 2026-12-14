"""Who your assistant is: its name, owner, model and voice (/data/config.json), and its brain files.

The brain files are written from templates in /app/brain into Claude Code's working folder (/data/workspace) every time
the assistant starts or the owner changes the name in setup, so the assistant always knows what it is called:
  PERSONA.md   how it speaks and works (added to every chat)
  CLAUDE.md    its handbook (Claude Code reads it automatically)
  .claude/agents/*.md   helper agents
Files the owner (or the assistant) adds in /data/workspace are kept; only the template-made files are refreshed, and
the handbook keeps everything below its "## Notes" line.
"""
import json, os, re, subprocess, time

import vault

VERSION = "1.0.0"
DATA = vault.DATA
CONFIG = os.path.join(DATA, "config.json")
WORKSPACE = os.path.join(DATA, "workspace")
TEMPLATES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "brain")
MODELS = {"claude-opus-5-5": "Claude Opus 5.5 - smartest", "claude-sonnet-5-5": "Claude Sonnet 5.5 - balanced (recommended)",
          "claude-haiku-5-5": "Claude Haiku 5.5 - fastest, cheapest"}
DEFAULT_MODEL = "claude-sonnet-5-5"
VOICES = {"am_michael": "Michael (US, male)", "af_heart": "Heart (US, female)", "bm_george": "George (UK, male)",
          "bf_emma": "Emma (UK, female)", "am_adam": "Adam (US, male)", "af_bella": "Bella (US, female)"}
DEFAULT_VOICE = "bm_george"
NOTES_MARK = "## Notes"


def config():
    try:
        c = json.load(open(CONFIG))
    except Exception:
        c = {}
    c.setdefault("name", os.environ.get("JARVIS_NAME") or "Jarvis")
    c.setdefault("owner", os.environ.get("JARVIS_OWNER") or "")
    c.setdefault("model", os.environ.get("JARVIS_MODEL") or DEFAULT_MODEL)
    c.setdefault("effort", "medium")
    c.setdefault("voice", os.environ.get("JARVIS_VOICE") or DEFAULT_VOICE)
    c.setdefault("address", os.environ.get("JARVIS_ADDRESS_AS") or "")
    return c


def update_config(changes, **extra):
    c = config()
    for k, v in dict(changes, **extra).items():
        if k == "name":
            v = re.sub(r"[^\w .'-]", "", str(v)).strip()[:30] or c["name"]
        if k == "model" and v not in MODELS:
            continue
        if k == "voice" and v not in VOICES:
            continue
        if k == "effort" and v not in ("low", "medium", "high"):
            continue
        c[k] = v
    os.makedirs(DATA, exist_ok=True)
    tmp = CONFIG + ".tmp"
    json.dump(c, open(tmp, "w"), indent=1)
    os.replace(tmp, CONFIG)
    return c


def _fill(text, c):
    hw = facts()
    return (text.replace("{{NAME}}", c["name"]).replace("{{OWNER}}", c.get("owner") or "the owner")
                .replace("{{ADDRESS}}", c.get("address") or (c.get("owner") or "the owner").split(" ")[0])
                .replace("{{DEPLOYMENT}}", hw).replace("{{PUBLIC_URL}}", os.environ.get("JARVIS_PUBLIC_URL", "(not set)"))
                .replace("{{VERSION}}", VERSION))


def facts():
    """What the installer found about the machine this assistant runs on (written to /data/install.json)."""
    try:
        i = json.load(open(os.environ.get("JARVIS_INSTALL_INFO", "/etc/assistant/install.json")))
    except Exception:
        return "unknown (no install.json)"
    hw = i.get("hardware", {})
    gpu = ", ".join(g.get("name", "?") for g in hw.get("gpus", [])) or "no GPU"
    return ("%s on %s (%s), %s CPU threads, %s GB RAM, %s; deployed as %s on %s"
            % (i.get("mode", "?"), hw.get("os", "?"), hw.get("arch", "?"), hw.get("cpus", "?"), hw.get("ram_gb", "?"), gpu,
               i.get("target", "?"), i.get("installed", "?")))


def render():
    """(Re)write the template-made brain files with the current name and settings."""
    c = config()
    os.makedirs(os.path.join(WORKSPACE, ".claude", "agents"), exist_ok=True)
    for root, _, files in os.walk(TEMPLATES):
        for fn in files:
            src = os.path.join(root, fn)
            rel = os.path.relpath(src, TEMPLATES)
            dst = os.path.join(WORKSPACE, rel.replace("agents" + os.sep, os.path.join(".claude", "agents") + os.sep)
                               if rel.startswith("agents" + os.sep) else rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            new = _fill(open(src, encoding="utf-8").read(), c)
            if fn == "CLAUDE.md" and os.path.exists(dst):      # keep the owner's and the assistant's own notes
                old = open(dst, encoding="utf-8").read()
                if NOTES_MARK in old and NOTES_MARK in new:
                    new = new.split(NOTES_MARK)[0] + NOTES_MARK + old.split(NOTES_MARK, 1)[1]
            with open(dst, "w", encoding="utf-8") as f:
                f.write(new)
    return c


def seed_journal(owner_name):
    """First memories, written once when the owner finishes setup."""
    import journal
    c = config()
    if journal.live(journal.load()):
        return
    who = c.get("owner") or owner_name or "the owner"
    journal.add("fact", "Who I am", "I am %s, %s's personal AI assistant, set up on %s with Build Your Own Jarvis %s. "
                "I run on my own server; every device %s uses (browser, desktop app, phone app) talks to me, so my memory "
                "follows them everywhere." % (c["name"], who, time.strftime("%d %B %Y"), VERSION, who), pinned=True, source="setup")
    journal.add("fact", "Where I run", facts(), source="setup")
    if os.environ.get("JARVIS_PUBLIC_URL"):
        journal.add("fact", "My address", "Devices reach me at %s (Tailscale keeps it private to the owner's devices)."
                    % os.environ["JARVIS_PUBLIC_URL"], source="setup")
    journal.add("preference", "Ground rules", "Never ask for, type, store or repeat passwords, API keys or tokens: the owner "
                "types them. Ask before anything that deletes data, restarts things other people use, changes security "
                "settings, spends money, or can't be undone. Only the owner approves new computers.", pinned=True, source="setup")


def ssh_public_key():
    """The assistant's own SSH key (made on first start). The owner adds the public half to machines it may manage."""
    d = os.path.join(DATA, "ssh")
    key = os.path.join(d, "id_ed25519")
    if not os.path.exists(key):
        os.makedirs(d, mode=0o700, exist_ok=True)
        try:
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "%s-assistant" % config()["name"].lower(),
                            "-f", key], check=True, timeout=20)
        except Exception:
            return ""
    try:
        return open(key + ".pub").read().strip()
    except Exception:
        return ""
