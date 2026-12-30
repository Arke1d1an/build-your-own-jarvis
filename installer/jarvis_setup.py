#!/usr/bin/env python3
"""Build Your Own Jarvis - installer and control tool. Works on Linux, macOS and Windows (Python 3.8+, standard library).

Interactive (recommended):   python3 installer/jarvis_setup.py
Command line, no questions:  python3 installer/jarvis_setup.py install --yes --name Friday --owner "Alex" [options]
    --target local | ssh://user@host | proxmox://root@host     where the assistant should run (default: ask)
    --voice am_michael|af_heart|bm_george|bf_emma|am_adam|af_bella     --model claude-sonnet-5-5|claude-opus-5-5|claude-haiku-5-5
    --no-tailscale  --ollama  --no-ollama  --https-port 443  --lan 192.168.1.0/24|off  --pve root@192.168.1.10
    --router admin@192.168.1.1 (pfSense/OPNsense, read with the assistant's SSH key)  --ears  --no-ears
    --ninja-name NAME (your guardian's name; made up if not given)  --autoblock (let him block attackers on a pfSense router)
Other commands:  detect | scan | status | logs [service] | update | restart | stop | start | tailscale | url | ca |
                 login (sign in to your Claude plan) | backup [folder] | uninstall [--purge]
"""
import argparse, base64, glob, getpass, ipaddress, json, os, platform, re, secrets, shutil, socket, subprocess, sys, tarfile, time
from concurrent.futures import ThreadPoolExecutor

VERSION = "3.0.0"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STACK = os.path.join(ROOT, "stack")
ENV = os.path.join(STACK, ".env")
IS_WIN, IS_MAC = os.name == "nt", sys.platform == "darwin"
VOICES = {"am_michael": "Michael (US, male)", "af_heart": "Heart (US, female)", "bm_george": "George (UK, male)",
          "bf_emma": "Emma (UK, female)", "am_adam": "Adam (US, male)", "af_bella": "Bella (US, female)"}
MODELS = {"claude-sonnet-5-5": "Sonnet 5.5 - balanced (recommended)", "claude-opus-5-5": "Opus 5.5 - smartest",
          "claude-haiku-5-5": "Haiku 5.5 - fastest, cheapest"}
C = {"b": "\033[1m", "c": "\033[36m", "g": "\033[32m", "y": "\033[33m", "r": "\033[31m", "0": "\033[0m"}
if IS_WIN or not sys.stdout.isatty():
    if IS_WIN:
        os.system("")          # turns on ANSI colours in Windows 10+ terminals
    if not sys.stdout.isatty():
        C = {k: "" for k in C}


def say(msg="", c=""):
    print((C.get(c, "") + msg + C["0"]) if c else msg, flush=True)


def run(cmd, check=True, capture=False, timeout=None, cwd=None, env=None):
    r = subprocess.run(cmd, cwd=cwd, env=env, timeout=timeout, text=True,
                       stdin=subprocess.DEVNULL if capture else None,      # `docker compose exec` would eat typed input
                       stdout=subprocess.PIPE if capture else None, stderr=subprocess.PIPE if capture else None)
    if check and r.returncode:
        raise SystemExit("Command failed (%d): %s\n%s" % (r.returncode, " ".join(cmd), (r.stderr or "")[-800:] if capture else ""))
    return r


def out(cmd, timeout=20):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout).stdout.strip()
    except Exception:
        return ""


def ask(q, default="", choices=None, secret=False):
    while True:
        hint = (" [%s]" % default) if default else ""
        a = (getpass.getpass if secret else input)("%s%s%s: " % (C["b"], q, C["0"]) + hint + " ").strip() or default
        if not choices or a in choices:
            return a
        say("  Please answer one of: " + ", ".join(choices), "y")


def yes(q, default=True):
    a = ask(q + (" (Y/n)" if default else " (y/N)"), "y" if default else "n").lower()
    return a.startswith("y")


# ================================================================== hardware detection
def detect():
    """What this computer is and what it can run."""
    hw = {"os": platform.system(), "os_version": platform.release(), "arch": platform.machine(), "hostname": socket.gethostname(),
          "cpus": os.cpu_count() or 1, "ram_gb": 0, "disk_free_gb": 0, "gpus": [], "virtual": "", "proxmox_host": False,
          "docker": "", "compose": "", "nvidia_runtime": False, "tailscale_cli": bool(shutil.which("tailscale"))}
    try:
        if hw["os"] == "Linux":
            hw["ram_gb"] = round(int(re.search(r"MemTotal:\s+(\d+)", open("/proc/meminfo").read()).group(1)) / 1048576, 1)
            hw["virtual"] = out(["systemd-detect-virt"]) if shutil.which("systemd-detect-virt") else ""
            hw["proxmox_host"] = os.path.isdir("/etc/pve")
            hw["distro"] = (re.search(r'PRETTY_NAME="([^"]+)"', open("/etc/os-release").read()) or [None, ""])[1]
        elif hw["os"] == "Darwin":
            hw["ram_gb"] = round(int(out(["sysctl", "-n", "hw.memsize"]) or 0) / 2**30, 1)
            hw["os_version"] = out(["sw_vers", "-productVersion"])
            if out(["sysctl", "-n", "machdep.cpu.brand_string"]).startswith("Apple"):
                hw["gpus"].append({"name": out(["sysctl", "-n", "machdep.cpu.brand_string"]) + " GPU", "vendor": "apple",
                                   "vram_gb": hw["ram_gb"]})
        elif IS_WIN:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("m", ctypes.c_ulong), ("t", ctypes.c_ulonglong), ("a", ctypes.c_ulonglong),
                            ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong), ("tv", ctypes.c_ulonglong),
                            ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]
            m = MS(); m.l = ctypes.sizeof(MS); ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            hw["ram_gb"] = round(m.t / 2**30, 1)
            hw["os_version"] = platform.version()
    except Exception:
        pass
    try:
        hw["disk_free_gb"] = round(shutil.disk_usage(ROOT).free / 2**30, 1)
    except Exception:
        pass
    if shutil.which("nvidia-smi"):
        for ln in out(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]).splitlines():
            p = [x.strip() for x in ln.split(",")]
            if len(p) == 2:
                hw["gpus"].append({"name": p[0], "vendor": "nvidia", "vram_gb": round(int(p[1]) / 1024, 1)})
    elif hw["os"] == "Linux" and shutil.which("lspci"):
        for ln in out(["lspci"]).splitlines():
            if re.search(r"VGA|3D|Display", ln) and re.search(r"AMD|Radeon|NVIDIA|Intel Arc", ln):
                hw["gpus"].append({"name": ln.split(": ", 1)[-1][:60], "vendor": "amd" if "AMD" in ln or "Radeon" in ln else
                                   "nvidia" if "NVIDIA" in ln else "intel", "vram_gb": None, "driver_missing": "NVIDIA" in ln})
    if IS_WIN and not hw["gpus"]:
        for ln in out(["powershell", "-NoProfile", "-Command",
                       "Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name }"]).splitlines():
            if ln.strip() and "Basic" not in ln:
                hw["gpus"].append({"name": ln.strip(), "vendor": "nvidia" if "NVIDIA" in ln else "amd" if "AMD" in ln or "Radeon" in ln
                                   else "intel", "vram_gb": None})
    if shutil.which("docker"):
        hw["docker"] = out(["docker", "version", "--format", "{{.Server.Version}}"]) or "installed (not running)"
        hw["compose"] = out(["docker", "compose", "version", "--short"])
        hw["nvidia_runtime"] = "nvidia" in out(["docker", "info", "--format", "{{json .Runtimes}}"])
    return hw


def describe(hw):
    gpu = ", ".join("%s%s" % (g["name"], " (%s GB)" % g["vram_gb"] if g.get("vram_gb") else "") for g in hw["gpus"]) or "none"
    lines = ["  Computer:  %s (%s %s %s%s)" % (hw["hostname"], hw["os"], hw.get("distro") or hw["os_version"], hw["arch"],
                                             ", virtual machine: " + hw["virtual"] if hw["virtual"] not in ("", "none") else ""),
             "  CPU/RAM:   %s threads, %s GB RAM, %s GB free disk" % (hw["cpus"], hw["ram_gb"], hw["disk_free_gb"]),
             "  GPU:       %s" % gpu,
             "  Docker:    %s" % ((hw["docker"] + (", compose " + hw["compose"] if hw["compose"] else ", compose MISSING"))
                                  if hw["docker"] else "not installed")]
    if hw["proxmox_host"]:
        lines.append("  This is a Proxmox VE host: better to put the assistant in its own VM (option 3).")
    return "\n".join(lines)


def verdict(hw):
    """(ok, notes) - can this computer run the assistant well?"""
    notes, ok = [], True
    if hw["ram_gb"] and hw["ram_gb"] < 4:
        ok = False; notes.append("less than 4 GB RAM: too little (8 GB or more recommended)")
    elif hw["ram_gb"] and hw["ram_gb"] < 8:
        notes.append("%s GB RAM works, 8 GB or more is smoother" % hw["ram_gb"])
    if hw["disk_free_gb"] and hw["disk_free_gb"] < 15:
        ok = False; notes.append("less than 15 GB free disk")
    if any(g["vendor"] == "nvidia" for g in hw["gpus"]):
        notes.append("NVIDIA GPU: local voice and local models will run on it" + ("" if hw["nvidia_runtime"] or not hw["docker"]
                     else " (after installing the NVIDIA Container Toolkit)"))
    elif any(g["vendor"] == "apple" for g in hw["gpus"]):
        notes.append("Apple Silicon: works; Docker can't use the Apple GPU, so local models run on the CPU")
    else:
        notes.append("no GPU: fine - the thinking happens in Claude; the voice runs on the CPU")
    if hw["os"] != "Linux":
        notes.append("%s works with Docker Desktop; for an always-on assistant a Linux server or VM is better" % hw["os"])
    return ok, notes


# ================================================================== network discovery
def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("10.255.255.255", 1)); ip = s.getsockname()[0]; s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def local_net():
    ip = local_ip()
    if os.path.exists("/proc/net/route") and shutil.which("ip"):
        for ln in out(["ip", "-o", "-4", "addr", "show"]).splitlines():
            m = re.search(r"inet (\d+\.\d+\.\d+\.\d+/\d+)", ln)
            if m and m.group(1).startswith(ip + "/"):
                net = ipaddress.ip_interface(m.group(1)).network
                return str(net) if net.prefixlen >= 22 else str(ipaddress.ip_interface(ip + "/24").network)
    return str(ipaddress.ip_interface(ip + "/24").network)


def _probe(ip):
    found = {}
    for port in (22, 8006, 445, 3389, 5900, 80, 443):
        try:
            with socket.create_connection((ip, port), timeout=0.5) as s:
                found[port] = ""
                if port == 22:
                    s.settimeout(1.5)
                    try:
                        found[22] = s.recv(120).decode("ascii", "replace").strip()
                    except Exception:
                        pass
        except OSError:
            pass
    if not found:
        return None
    try:
        name = socket.gethostbyaddr(ip)[0].split(".")[0]
    except Exception:
        name = ""
    kind = ("Proxmox VE host" if 8006 in found else
            "Linux server (%s)" % (re.search(r"(Ubuntu|Debian|Raspbian|Fedora|FreeBSD)", found[22]) or [None, "SSH"])[1]
            if 22 in found and not (445 in found and 3389 in found) else
            "Windows" if 445 in found or 3389 in found else "Mac" if 5900 in found and 22 in found else "device")
    return {"ip": ip, "name": name, "ports": sorted(found), "kind": kind, "ssh": found.get(22, "")}


def scan(net=None, quiet=False):
    net = net or local_net()
    hosts = [str(h) for h in ipaddress.ip_network(net, strict=False).hosts()][:1024]
    if not quiet:
        say("Looking for servers on %s (a few seconds)..." % net)
    with ThreadPoolExecutor(128) as ex:
        res = [r for r in ex.map(_probe, hosts) if r]
    me = local_ip()
    return [r for r in res if r["ip"] != me and (22 in r["ports"] or 8006 in r["ports"])], res


# ================================================================== Docker
def ensure_docker(hw, assume_yes=False):
    if hw["docker"] and hw["compose"] and "not running" not in hw["docker"]:
        return True
    if hw["docker"] and "not running" in hw["docker"]:
        say("Docker is installed but not running. Start Docker Desktop (or `sudo systemctl start docker`), then run again.", "y")
        return False
    say("\nDocker is needed (it runs every part of the assistant in its own container).", "b")
    if hw["os"] == "Linux":
        say("I can install Docker Engine with Docker's official script (https://get.docker.com). It needs sudo;")
        say("you type your password yourself if asked.")
        if assume_yes or yes("Install Docker now?"):
            run(["sh", "-c", "curl -fsSL https://get.docker.com -o /tmp/get-docker.sh && sudo sh /tmp/get-docker.sh"])
            user = getpass.getuser()
            if user != "root":
                run(["sudo", "usermod", "-aG", "docker", user], check=False)
                say("Added %s to the docker group. Log out and back in (or run `newgrp docker`), then run the installer again." % user, "y")
                return False
            return True
    elif IS_WIN:
        say("Install Docker Desktop:  winget install -e --id Docker.DockerDesktop   (or from docker.com),")
        say("start it once, accept its terms, then run this installer again. (Docker Desktop is free for personal use and")
        say("small businesses; larger companies need a subscription.)")
        if shutil.which("winget") and (assume_yes or yes("Run that winget command now?")):
            run(["winget", "install", "-e", "--id", "Docker.DockerDesktop"], check=False)
    elif IS_MAC:
        say("Install Docker Desktop for Mac from https://www.docker.com/products/docker-desktop/ " +
            ("or: brew install --cask docker" if shutil.which("brew") else ""))
        say("Start it once, then run this installer again.")
    return False


def compose(*args, capture=False, check=True, timeout=None):
    files = ["-f", os.path.join(STACK, "docker-compose.yml")]
    env = read_env()
    if env.get("USE_GPU") == "1":
        files += ["-f", os.path.join(STACK, "docker-compose.gpu.yml")]
    if env.get("LANSCAN") == "1":
        files += ["-f", os.path.join(STACK, "docker-compose.lan.yml")]
    if env.get("DISCOVERY") == "1":
        files += ["-f", os.path.join(STACK, "docker-compose.discovery.yml")]
    # local add-ons (for example the ISO's World Watch / trading room / GPU files), loaded last so they win
    for extra in sorted(glob.glob(os.path.join(STACK, "docker-compose.local*.yml"))):
        files += ["-f", extra]
    profiles = []
    for p in ("tailscale", "ollama", "ears"):
        if env.get("ENABLE_" + p.upper()) in ("1", "true"):
            profiles += ["--profile", p]
    return run(["docker", "compose", "--env-file", ENV] + files + profiles + list(args), capture=capture, check=check,
               timeout=timeout, cwd=STACK)


# ================================================================== settings (.env)
def read_env():
    d = {}
    if os.path.exists(ENV):
        for ln in open(ENV, encoding="utf-8"):
            if "=" in ln and not ln.startswith("#"):
                k, v = ln.rstrip("\n").split("=", 1); d[k] = v
    return d


def write_env(d):
    lines = ["# Written by the Build Your Own Jarvis installer. Keep it private: it holds this install's internal tokens",
             "# (not your Anthropic API key - that is stored encrypted inside the assistant)."]
    lines += ["%s=%s" % (k, v) for k, v in d.items()]
    with open(ENV, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    if not IS_WIN:
        os.chmod(ENV, 0o600)


def slug(name):
    return re.sub(r"[^a-z0-9-]", "", name.lower().replace(" ", "-"))[:30] or "jarvis"


# ================================================================== install on THIS computer
def install_here(o, hw):
    say("\n== Installing %s on this computer" % o["name"], "c")
    if not ensure_docker(hw, o["yes"]):
        return 1
    ip = local_ip()
    env = read_env()
    sites = ["https://localhost"] + (["https://%s" % ip] if ip != "127.0.0.1" else [])   # Caddy listens on 443 inside
    port = o.get("https_port") or 443
    public = sites[-1] + ("" if port == 443 else ":%d" % port)                           # what browsers use
    gpu = any(g["vendor"] == "nvidia" for g in hw["gpus"]) and hw["nvidia_runtime"] and hw["os"] == "Linux"
    lan = o.get("lan") if o.get("lan") not in (None, "") else local_net()
    env.update({
        "COMPOSE_PROJECT_NAME": slug(o["name"]),
        "JARVIS_NAME": o["name"], "JARVIS_OWNER": o["owner"], "JARVIS_VOICE": o["voice"], "JARVIS_MODEL": o["model"],
        "JARVIS_BRIDGE_TOKEN": env.get("JARVIS_BRIDGE_TOKEN") or secrets.token_urlsafe(32),
        "WEBUI_SECRET_KEY": env.get("WEBUI_SECRET_KEY") or secrets.token_urlsafe(32),
        "JARVIS_SITES": ", ".join(sites), "JARVIS_DEFAULT_SNI": ip if ip != "127.0.0.1" else "localhost",
        "HTTPS_PORT": str(port), "LOCAL_HTTP_PORT": str(o.get("local_port") or 3000),
        "JARVIS_PUBLIC_URL": env.get("JARVIS_PUBLIC_URL") if ".ts.net" in env.get("JARVIS_PUBLIC_URL", "") else public,
        "JARVIS_LAN": "" if lan == "off" else lan, "JARVIS_PVE": o.get("pve") or env.get("JARVIS_PVE", ""),
        "ENABLE_TAILSCALE": "1" if o["tailscale"] else "0", "TS_HOSTNAME": slug(o["name"]),
        "ENABLE_OLLAMA": "true" if o["ollama"] else "false", "USE_GPU": "1" if gpu else "0",
        "TZ": o.get("tz") or env.get("TZ") or guess_tz(),
        "JARVIS_ROUTER": o.get("router") or env.get("JARVIS_ROUTER", ""), "JARVIS_HOST_IP": ip if ip != "127.0.0.1" else "",
        "KAGE_NAME": o.get("ninja_name") or env.get("KAGE_NAME", ""),
        "KAGE_AUTOBLOCK": "true" if o.get("autoblock") or env.get("KAGE_AUTOBLOCK") == "true" else "false",
        "ENABLE_EARS": "true" if o.get("ears") else "false", "EARS_DEVICE": "cuda" if gpu else "cpu",
        # the network helper needs the host's own network: Linux Docker Engine only (not Docker Desktop)
        "LANSCAN": "1" if hw["os"] == "Linux" and lan != "off" and not is_docker_desktop() else "0",
        # the apps' "find on my network" (udp/47474): same host-network limit as the network helper
        "DISCOVERY": env.get("DISCOVERY") or ("1" if hw["os"] == "Linux" and not is_docker_desktop() else "0"),
    })
    write_env(env)
    extra = os.path.join(STACK, "caddy-extra")
    os.makedirs(extra, exist_ok=True)
    ears_route = os.path.join(extra, "ears.caddy")
    if o.get("ears"):
        shutil.copy(os.path.join(extra, "ears.caddy.example"), ears_route)
    elif os.path.exists(ears_route):
        os.remove(ears_route)
    info = {"mode": o.get("mode", "standalone"), "target": o.get("target_desc", "this computer"), "installed": time.strftime("%Y-%m-%d"),
            "version": VERSION, "hardware": {k: hw[k] for k in ("os", "os_version", "arch", "cpus", "ram_gb", "gpus", "virtual")}}
    with open(os.path.join(STACK, "install.json"), "w") as f:
        json.dump(info, f, indent=1)
    say("Building and starting the containers. The first time downloads about 3-6 GB; this can take a while...")
    compose("up", "-d", "--build", "--remove-orphans")
    if o["ollama"]:
        say("Fetching the fast lane's small local model (llama3.2:3b, about 2 GB)...")
        compose("exec", "-T", "ollama", "ollama", "pull", env.get("JARVIS_FAST_MODEL") or "llama3.2:3b", check=False)
    if o.get("ears"):
        say("Ears downloads its speech and face models on its first start (0.6-2 GB); it is ready a few minutes later.")
    wait_healthy()
    if o["tailscale"]:
        tailscale_login(wait=not o["yes"])
    finish(o)
    return 0


def is_docker_desktop():
    r = run(["docker", "info", "--format", "{{.OperatingSystem}}"], check=False, capture=True)
    return "Docker Desktop" in ((r.stdout or "") if r else "")


def guess_tz():
    if os.path.exists("/etc/timezone"):
        return open("/etc/timezone").read().strip()
    link = os.path.realpath("/etc/localtime") if os.path.exists("/etc/localtime") else ""
    return link.split("zoneinfo/")[-1] if "zoneinfo/" in link else "UTC"


def wait_healthy(limit=240):
    say("Waiting for the assistant to start...")
    t = time.time()
    while time.time() - t < limit:
        r = compose("exec", "-T", "core", "curl", "-fsS", "http://127.0.0.1:8765/health", capture=True, check=False)
        if r.returncode == 0:
            say("  core is up.", "g"); return True
        time.sleep(4)
    say("  core did not answer yet; check with: jarvisctl logs core", "y")
    return False


def tailscale_login(wait=True):
    say("\n== Tailscale (private access from your phone and laptop, anywhere)", "c")
    url = ""
    for _ in range(30):
        st = compose("exec", "-T", "tailscale", "tailscale", "status", "--json", capture=True, check=False)
        try:
            j = json.loads(st.stdout)
        except Exception:
            j = {}
        if j.get("BackendState") == "Running":
            return tailscale_done(j)
        url = j.get("AuthURL") or url
        if not url:
            lg = compose("logs", "--no-color", "--tail", "60", "tailscale", capture=True, check=False).stdout
            m = re.findall(r"https://login\.tailscale\.com/\S+", lg)
            url = m[-1] if m else ""
        if url:
            break
        time.sleep(2)
    if not url:
        say("Couldn't get a Tailscale sign-in link yet. Later run: jarvisctl tailscale", "y"); return
    say("Open this link and sign in to YOUR Tailscale account (free for personal use) to add the assistant:", "b")
    say("  " + url, "g")
    say("Also, once, in the Tailscale admin console: DNS > enable MagicDNS and HTTPS Certificates.")
    if not wait:
        return
    say("Waiting for you to sign in (Ctrl+C to skip; run `jarvisctl tailscale` later)...")
    try:
        for _ in range(300):
            st = compose("exec", "-T", "tailscale", "tailscale", "status", "--json", capture=True, check=False)
            try:
                j = json.loads(st.stdout)
            except Exception:
                j = {}
            if j.get("BackendState") == "Running":
                return tailscale_done(j)
            time.sleep(3)
    except KeyboardInterrupt:
        say("\nSkipped. Run `jarvisctl tailscale` when you're ready.")


def tailscale_done(j):
    dns = (j.get("Self") or {}).get("DNSName", "").rstrip(".")
    if not dns:
        return
    url = "https://" + dns
    env = read_env()
    if env.get("JARVIS_PUBLIC_URL") != url:
        env["JARVIS_PUBLIC_URL"] = url
        write_env(env)
        compose("up", "-d", "core")
    say("Tailscale is connected. From any of your devices with Tailscale on: %s" % url, "g")
    say("(If the page doesn't load, enable HTTPS Certificates in the Tailscale admin console > DNS.)")


def finish(o):
    env = read_env()
    url = env.get("JARVIS_PUBLIC_URL", "https://localhost")
    say("\n" + "=" * 70, "c")
    say("  %s is running." % o["name"], "g")
    say("=" * 70, "c")
    say("  1. Open  %s   (on this computer also: http://127.0.0.1:%s)" % (url, env.get("LOCAL_HTTP_PORT", "3000")))
    if ".ts.net" not in url:
        say("     Your browser will warn about the certificate the first time: it is the assistant's own. Continue.")
    say("  2. Create the first account - it becomes the owner (admin).")
    say("  3. A setup panel appears: paste your Anthropic API key there (https://console.anthropic.com),")
    say("     or choose your Claude plan (Pro/Max) and run  %s login  here once." % ("jarvisctl.cmd" if IS_WIN else "./jarvisctl"))
    say("     A key is checked, stored encrypted, and never goes into a chat.")
    say("  4. Set your home (house, apartment, office) for the network map, and meet your guardian ninja:")
    say("     click the %s title in the HUD, or press Ctrl+Alt+N." % o["name"].upper())
    say("  5. Click the head's \u25a6 button for Systems connected, to add your other computers (Windows, Mac, Linux).")
    say("\n  Control it with:  %s status | logs | update | restart | stop | tailscale | login | backup" %
        ("jarvisctl.cmd" if IS_WIN else "./jarvisctl"))


# ================================================================== install on ANOTHER computer (SSH)
def pack_repo():
    """The project as a .tar.gz in memory (without local settings)."""
    import io
    buf = io.BytesIO()
    skip = {".git", "__pycache__", ".env", "install.json", "ears.caddy"}
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for top in ("core", "ears", "hands", "stack", "installer", "apps", "optional", "docs", "install.sh", "jarvisctl", "README.md", "LICENSE",
                    "SECURITY.md"):
            p = os.path.join(ROOT, top)
            if os.path.exists(p):
                t.add(p, arcname=top, filter=lambda ti: None if os.path.basename(ti.name) in skip else ti)
    return buf.getvalue()


def install_remote(o, dest):
    """dest = user@host. Copies the project over SSH and runs the installer there (you type any passwords)."""
    if not shutil.which("ssh"):
        say("This needs an SSH client (built into Windows 10+, macOS and Linux).", "r"); return 1
    say("\n== Installing %s on %s over SSH" % (o["name"], dest), "c")
    say("You may be asked for that server's password (and later for sudo). Type it there; it is never stored.")
    folder = "build-your-own-jarvis"
    data = pack_repo()
    p = subprocess.Popen(["ssh", dest, "mkdir -p ~/%s && tar -xzf - -C ~/%s && echo copied" % (folder, folder)], stdin=subprocess.PIPE)
    p.communicate(data)
    if p.returncode:
        say("Copying failed. Check you can log in with: ssh " + dest, "r"); return 1
    flags = ["--yes", "--name", o["name"], "--owner", o["owner"], "--voice", o["voice"], "--model", o["model"], "--target", "local",
             "--mode", "server"]
    flags += [] if o["tailscale"] else ["--no-tailscale"]
    flags += ["--ollama"] if o["ollama"] else ["--no-ollama"]
    flags += ["--ears"] if o.get("ears") else ["--no-ears"]
    for k in ("pve", "router", "lan"):
        if o.get(k):
            flags += ["--" + k, o[k]]
    if o.get("ninja_name"):
        flags += ["--ninja-name", o["ninja_name"]]
    if o.get("autoblock"):
        flags += ["--autoblock"]
    q = " ".join("'%s'" % f.replace("'", "'\\''") for f in flags)
    r = subprocess.run(["ssh", "-t", dest, "cd ~/%s && sh install.sh %s" % (folder, q)])
    return r.returncode


# ================================================================== new VM on Proxmox (beta)
PVE_SCRIPT = r'''
set -euo pipefail
VMID=$(pvesh get /cluster/nextid)
NAME="__NAME__"; CORES=__CORES__; MEM=__MEM__; DISK=__DISK__
STORE=$(pvesm status --content images | awk 'NR>1 && $3=="active" {print $1; exit}')
BRIDGE=$(ip -o link show type bridge | awk -F': ' '{print $2}' | grep -m1 '^vmbr' || echo vmbr0)
IMG=/var/lib/vz/template/iso/byoj-ubuntu-24.04-cloudimg-amd64.img
[ -f "$IMG" ] || curl -fL -o "$IMG" https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img
echo "Creating VM $VMID ($NAME) on $STORE / $BRIDGE: $CORES cores, $MEM MB RAM, $DISK GB disk"
qm create $VMID --name "$NAME" --cores $CORES --memory $MEM --cpu host --net0 virtio,bridge=$BRIDGE --scsihw virtio-scsi-single \
  --ostype l26 --agent enabled=1 --serial0 socket --vga serial0
qm set $VMID --scsi0 "$STORE:0,import-from=$IMG,discard=on,ssd=1" >/dev/null
qm resize $VMID scsi0 ${DISK}G >/dev/null
qm set $VMID --ide2 "$STORE:cloudinit" --boot order=scsi0 --ipconfig0 ip=dhcp --ciuser assistant >/dev/null
printf '%s\n' "__PUBKEY__" > /tmp/byoj-key.pub; qm set $VMID --sshkeys /tmp/byoj-key.pub >/dev/null; rm -f /tmp/byoj-key.pub
qm start $VMID
MAC=$(qm config $VMID | grep -oiE 'virtio=[0-9A-F:]{17}' | cut -d= -f2 | tr 'A-F' 'a-f')
NET=$(ip -o -4 addr show dev $BRIDGE | awk '{print $4}' | head -n1)
echo "Waiting for the VM to boot and get an address (MAC $MAC)..."
for i in $(seq 1 60); do
  sleep 5
  IP=$(ip neigh | grep -i "$MAC" | awk '{print $1}' | head -n1)
  if [ -z "$IP" ] && [ -n "$NET" ] && [ $((i % 4)) -eq 0 ]; then
    python3 -c "import ipaddress,subprocess;[subprocess.Popen(['ping','-c1','-W1',str(h)],stdout=subprocess.DEVNULL) for h in ipaddress.ip_network('$NET',strict=False).hosts()]" ; sleep 3
    IP=$(ip neigh | grep -i "$MAC" | awk '{print $1}' | head -n1)
  fi
  if [ -n "$IP" ]; then echo "BYOJ_VM_IP=$IP"; echo "BYOJ_VMID=$VMID"; exit 0; fi
done
echo "The VM started but I couldn't see its address. Find it in Proxmox (VM $VMID > Summary) and run the installer with --target ssh://assistant@<ip>"
exit 3
'''


def ensure_local_ssh_key():
    home = os.path.expanduser("~")
    for n in ("id_ed25519.pub", "id_ecdsa.pub", "id_rsa.pub"):
        p = os.path.join(home, ".ssh", n)
        if os.path.exists(p):
            return open(p).read().strip()
    say("You have no SSH key yet; making one (~/.ssh/id_ed25519) so you can reach the new VM without a password.")
    os.makedirs(os.path.join(home, ".ssh"), exist_ok=True)
    run(["ssh-keygen", "-t", "ed25519", "-N", "", "-f", os.path.join(home, ".ssh", "id_ed25519")])
    return open(os.path.join(home, ".ssh", "id_ed25519.pub")).read().strip()


def install_proxmox(o, dest):
    say("\n== Creating a new Ubuntu 24.04 VM for %s on your Proxmox host %s (beta)" % (o["name"], dest), "c")
    pub = ensure_local_ssh_key()
    cores, mem, disk = o.get("vm_cores", 4), o.get("vm_mem", 8192), o.get("vm_disk", 64)
    say("  VM: %d cores, %d MB RAM, %d GB disk, Ubuntu cloud image, your SSH key, DHCP address." % (cores, mem, disk))
    if not o["yes"] and not yes("Create it now?"):
        return 1
    script = (PVE_SCRIPT.replace("__NAME__", slug(o["name"])).replace("__CORES__", str(cores)).replace("__MEM__", str(mem))
              .replace("__DISK__", str(disk)).replace("__PUBKEY__", pub.replace('"', "")))
    p = subprocess.run(["ssh", dest, "bash -s"], input=script, text=True, capture_output=True)
    sys.stdout.write(p.stdout[-3000:])
    m = re.search(r"BYOJ_VM_IP=([\d.]+)", p.stdout)
    if not m:
        say((p.stderr or "")[-1500:], "r"); return 1
    ip = m.group(1)
    say("VM is up at %s. Waiting for it to finish its first boot..." % ip)
    for _ in range(60):
        if subprocess.run(["ssh", "-o", "StrictHostKeyChecking=accept-new", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
                           "assistant@" + ip, "cloud-init status --wait >/dev/null 2>&1; echo ready"],
                          capture_output=True, text=True).stdout.strip().endswith("ready"):
            break
        time.sleep(5)
    o["mode"] = "server (Proxmox VM)"
    return install_remote(o, "assistant@" + ip)


# ================================================================== the wizard
def banner():
    say("""
   ____        _ _     _  __   __                ___
  | __ ) _   _(_) | __| | \\ \\ / /__  _   _ _ __  / _ \\__      ___ __
  |  _ \\| | | | | |/ _` |  \\ V / _ \\| | | | '__|| | | \\ \\ /\\ / / '_ \\
  | |_) | |_| | | | (_| |   | | (_) | |_| | |   | |_| |\\ V  V /| | | |
  |____/ \\__,_|_|_|\\__,_|   |_|\\___/ \\__,_|_|    \\___/  \\_/\\_/ |_| |_|   JARVIS  v%s
""" % VERSION, "c")


def wizard(a):
    banner()
    say("This sets up your own AI assistant: a chat window with a voice, a brain (Claude), an encrypted memory, and the")
    say("ability to see and control your computers when you allow it. You choose its name.\n")
    say("== What I found on this computer", "c")
    hw = detect()
    say(describe(hw))
    ok, notes = verdict(hw)
    for n in notes:
        say("   - " + n, "g" if ok else "y")

    servers = []
    if a.target is None and (a.yes is False):
        if yes("\nLook for servers on your network that could host the assistant?"):
            servers, _ = scan()
            if servers:
                say("Found:")
                for i, s in enumerate(servers, 1):
                    say("  %d) %-15s %-18s %s" % (i, s["ip"], s["name"] or "", s["kind"]))
            else:
                say("No SSH or Proxmox servers answered.")

    target = a.target
    if not target:
        say("\n== Where should the assistant live?", "c")
        say("  1) This computer%s" % ("" if ok else "  (not recommended: " + "; ".join(n for n in notes if "less" in n) + ")"))
        say("  2) A Linux server on my network (I log in to it over SSH)")
        say("  3) A new VM on my Proxmox host (I create it for you - beta)")
        say("  4) Just show me the plan, install nothing")
        c = ask("Choose", "2" if hw["proxmox_host"] or (servers and not ok) else "1", ["1", "2", "3", "4"])
        if c == "4":
            say("\nPlan: Docker Compose stack (core brain + chat window + voice + HTTPS proxy + optional Tailscale/Ollama).")
            say("Needs: 8 GB RAM, 15 GB disk, Docker, an Anthropic API key. Run again and pick 1, 2 or 3.")
            return 0
        if c == "1":
            target = "local"
        else:
            pve = [s for s in servers if s["kind"].startswith("Proxmox")]
            lin = [s for s in servers if not s["kind"].startswith("Proxmox")]
            pool = pve if c == "3" else lin
            dflt = pool[0]["ip"] if pool else ""
            host = ask("Server address (IP or name)", dflt)
            user = ask("User name to log in as", "root" if c == "3" else getpass.getuser())
            target = ("proxmox://" if c == "3" else "ssh://") + "%s@%s" % (user, host)

    say("\n== Your assistant", "c")
    name = a.name or ask("What should your assistant be called?", "Jarvis")
    name = re.sub(r"[^\w .'-]", "", name).strip()[:30] or "Jarvis"
    owner = a.owner or ask("And what's your name?", getpass.getuser().title())
    if a.voice:
        voice = a.voice
    else:
        say("Voices: " + ", ".join("%s=%s" % (i, v) for i, v in enumerate(VOICES.values(), 1)))
        voice = list(VOICES)[int(ask("Voice", "3", [str(i) for i in range(1, len(VOICES) + 1)])) - 1]
    model = a.model or list(MODELS)[int(ask("Brain: 1=Sonnet 5.5 (recommended) 2=Opus 5.5 (smartest) 3=Haiku 5.5 (cheapest)",
                                            "1", ["1", "2", "3"])) - 1]
    ts = a.tailscale if a.tailscale is not None else yes("Use Tailscale so your phone and laptop can reach %s from anywhere, privately?" % name)
    big = hw["ram_gb"] >= 16 or any(g["vendor"] == "nvidia" for g in hw["gpus"])
    oll = a.ollama if a.ollama is not None else (big and yes("Add the fast lane: a small local model (Ollama) that answers quick questions "
                                                                  "instantly and for free? (about 2 GB; best with 16 GB RAM or a GPU)", False))
    ears = a.ears if a.ears is not None else yes("Add Ears: wake word (\"%s, ...\"), voice ID and face ID, all on your own server? "
                                                 "(downloads 0.6-2 GB)" % name, False)
    o = {"name": name, "owner": owner, "voice": voice, "model": model, "tailscale": ts, "ollama": oll, "ears": ears, "yes": a.yes,
         "https_port": a.https_port, "local_port": a.local_port, "lan": a.lan, "pve": a.pve, "router": a.router,
         "ninja_name": a.ninja_name, "autoblock": a.autoblock,
         "mode": a.mode or ("server" if hw["os"] == "Linux" else "standalone")}
    return deploy(o, target, hw)


def deploy(o, target, hw):
    if target == "local":
        o["target_desc"] = "this computer (%s)" % hw["hostname"]
        return install_here(o, hw)
    if target.startswith("ssh://"):
        return install_remote(o, target[6:])
    if target.startswith("proxmox://"):
        return install_proxmox(o, target[10:])
    say("Unknown target: " + target, "r")
    return 1


# ================================================================== control commands (jarvisctl)
def cmd_status():
    env = read_env()
    if not env:
        say("Not installed here yet. Run the installer first.", "y"); return 1
    say("%s - %s" % (env.get("JARVIS_NAME"), env.get("JARVIS_PUBLIC_URL")), "b")
    compose("ps")
    r = compose("exec", "-T", "core", "curl", "-fsS", "http://127.0.0.1:8765/health", capture=True, check=False)
    say("brain: " + (r.stdout.strip() or "not answering"))
    return 0


def cmd_update():
    say("Updating Build Your Own Jarvis...")
    if os.path.isdir(os.path.join(ROOT, ".git")) and shutil.which("git"):
        run(["git", "-C", ROOT, "pull", "--ff-only"])
    else:
        say("(Not a git checkout: download the latest release over this folder, keeping stack/.env, then run update again.)", "y")
    compose("pull", "--ignore-buildable", check=False)
    compose("up", "-d", "--build", "--remove-orphans")
    wait_healthy()
    return 0


def cmd_backup(folder):
    env = read_env()
    folder = folder or os.path.join(ROOT, "backups")
    os.makedirs(folder, exist_ok=True)
    proj = env.get("COMPOSE_PROJECT_NAME", "jarvis")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    say("Backing up the assistant's data (encrypted files stay encrypted)...")
    for vol in ("core-data", "openwebui-data", "caddy-data"):
        run(["docker", "run", "--rm", "-v", "%s_%s:/v:ro" % (proj, vol), "-v", "%s:/b" % os.path.abspath(folder), "alpine",
             "tar", "-czf", "/b/%s-%s-%s.tar.gz" % (proj, vol, stamp), "-C", "/v", "."])
    shutil.copy(ENV, os.path.join(folder, "%s-env-%s" % (proj, stamp)))
    say("Saved in %s. The core-data backup includes the master key (keys/master.key): keep backups somewhere safe." % folder, "g")
    return 0


def cmd_uninstall(purge):
    say("This stops and removes the assistant's containers.%s" % (" It also DELETES all its data (chats, memory, settings)."
        if purge else " Your data is kept (Docker volumes); reinstall to get it back."), "y")
    if not yes("Continue?", False):
        return 1
    compose("down", *(["-v"] if purge else []))
    return 0


def main():
    p = argparse.ArgumentParser(description="Build Your Own Jarvis installer and control tool")
    p.add_argument("command", nargs="?", default="install")
    p.add_argument("arg", nargs="?")
    p.add_argument("--yes", action="store_true", help="no questions (use defaults and given options)")
    p.add_argument("--name"); p.add_argument("--owner"); p.add_argument("--voice", choices=list(VOICES))
    p.add_argument("--model", choices=list(MODELS)); p.add_argument("--target")
    p.add_argument("--tailscale", dest="tailscale", action="store_true", default=None)
    p.add_argument("--no-tailscale", dest="tailscale", action="store_false")
    p.add_argument("--ollama", dest="ollama", action="store_true", default=None)
    p.add_argument("--no-ollama", dest="ollama", action="store_false")
    p.add_argument("--https-port", type=int); p.add_argument("--local-port", type=int); p.add_argument("--lan"); p.add_argument("--pve"); p.add_argument("--mode")
    p.add_argument("--ears", dest="ears", action="store_true", default=None)
    p.add_argument("--no-ears", dest="ears", action="store_false")
    p.add_argument("--router"); p.add_argument("--ninja-name"); p.add_argument("--autoblock", action="store_true")
    p.add_argument("--purge", action="store_true")
    a = p.parse_args()
    c = a.command
    if c == "install":
        if a.yes:
            a.name = a.name or "Jarvis"; a.owner = a.owner or getpass.getuser().title(); a.voice = a.voice or "bm_george"
            a.model = a.model or "claude-sonnet-5-5"; a.target = a.target or "local"
            a.tailscale = True if a.tailscale is None else a.tailscale; a.ollama = bool(a.ollama); a.ears = bool(a.ears)
            hw = detect()
            o = {"name": a.name, "owner": a.owner, "voice": a.voice, "model": a.model, "tailscale": a.tailscale, "ollama": a.ollama,
                 "ears": a.ears, "yes": True, "https_port": a.https_port, "local_port": a.local_port, "lan": a.lan, "pve": a.pve,
                 "router": a.router, "ninja_name": a.ninja_name, "autoblock": a.autoblock, "mode": a.mode or "server"}
            return deploy(o, a.target, hw)
        return wizard(a)
    if c == "detect":
        hw = detect(); say(describe(hw)); say(json.dumps(hw, indent=1)); return 0
    if c == "scan":
        servers, allh = scan(a.arg)
        for s in allh:
            say("%-15s %-20s %-28s ports %s" % (s["ip"], s["name"], s["kind"], s["ports"]))
        return 0
    if c == "status":
        return cmd_status()
    if c == "logs":
        compose("logs", "--tail", "200", *( [a.arg] if a.arg else [])); return 0
    if c in ("restart", "stop", "start"):
        compose(c); return 0
    if c == "update":
        return cmd_update()
    if c == "tailscale":
        tailscale_login(); return 0
    if c == "login":       # sign the brain in to the owner's Claude plan (Pro/Max): opens a link to approve in a browser
        say("Signing %s in to your Claude plan. Open the link it shows, approve, and paste the code back here if asked." % read_env().get("JARVIS_NAME", "the assistant"))
        r = compose("exec", "core", "claude", "auth", "login", check=False)
        say("Then open Settings (<address>/#assistant-setup) and choose \"My Claude plan\"." if r and r.returncode == 0 else
            "Sign-in did not finish. Run it again when ready.", "g" if r and r.returncode == 0 else "y")
        return 0
    if c == "url":
        say(read_env().get("JARVIS_PUBLIC_URL", "(not installed)")); return 0
    if c == "ca":          # the assistant's own certificate authority, to compare in the desktop app / install on phones
        r = compose("exec", "-T", "core", "cat", "/caddy-data/public/root.crt", capture=True, check=False)
        pem = r.stdout.strip()
        if not pem.startswith("-----BEGIN CERTIFICATE"):
            say("Certificate not found yet (is the assistant running?)", "y"); return 1
        import hashlib
        der = base64.b64decode("".join(l for l in pem.splitlines() if not l.startswith("-----")))
        fp = hashlib.sha256(der).hexdigest().upper()
        say("SHA-256 fingerprint: " + ":".join(fp[i:i + 2] for i in range(0, len(fp), 2)), "b")
        out_file = os.path.join(ROOT, "assistant-ca.crt")
        with open(out_file, "w") as f:
            f.write(pem + "\n")
        say("Saved as %s (devices can also download it from <address>/hands/ca.pem)." % out_file)
        return 0
    if c == "backup":
        return cmd_backup(a.arg)
    if c == "uninstall":
        return cmd_uninstall(a.purge)
    p.print_help()
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        say("\nStopped.")
        sys.exit(130)
