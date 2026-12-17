"""How the brain signs in to Claude: the owner's Anthropic API key (pay per use, stored encrypted) or the owner's own
Claude plan (Pro/Max: `./jarvisctl login` once, then chats count toward the plan's usage limits instead of a bill).
Chosen in the setup panel (config "auth": "api" | "subscription"); read on every turn, so switching needs no restart."""
import json, os, subprocess, time

import vault, brain

_plan = {"at": 0, "ok": False, "how": ""}


def auth_mode():
    return "subscription" if brain.config().get("auth") == "subscription" else "api"


def plan_status(force=False):
    """(logged_in, method) from `claude auth status`, cached for a minute."""
    if force or time.time() - _plan["at"] > 60:
        try:
            p = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=20,
                               env={k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "JARVIS_BRIDGE_TOKEN")})
            j = json.loads(p.stdout or "{}")
            _plan.update(ok=bool(j.get("loggedIn")) and j.get("authMethod") not in (None, "api_key", "apiKey"), how=str(j.get("authMethod") or ""))
        except Exception:
            _plan.update(ok=False, how="")
        _plan["at"] = time.time()
    return _plan["ok"], _plan["how"]


def configured():
    if auth_mode() == "subscription":
        return plan_status()[0]
    return bool(vault.get_secret("anthropic_api_key"))


def claude_env():
    """Claude Code gets the API key (decrypted for the run only) or, on a plan, no key so it uses the plan's sign-in."""
    env = {k: v for k, v in os.environ.items() if k not in ("JARVIS_BRIDGE_TOKEN", "ANTHROPIC_API_KEY")}
    env["DISABLE_AUTOUPDATER"] = "1"
    if auth_mode() != "subscription":
        env["ANTHROPIC_API_KEY"] = vault.get_secret("anthropic_api_key") or ""
    return env
