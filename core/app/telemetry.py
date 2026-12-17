# Live temperatures, load and a parts list (CPUs, GPUs, disks, network cards, MAC addresses) for the network map.
# Imported and started by hands_hub.py. Read-only everywhere. Every source is optional and uses only access the owner
# has already given the assistant:
#   self       the computer the assistant runs on (/proc is the host's, nvidia-smi when the GPU is shared with core)
#   Proxmox    JARVIS_PVE=root@<ip>: host + every VM (pvesh, lspci, qm config) through the assistant's SSH key
#   router     JARVIS_ROUTER=admin@<ip>: pfSense or OPNsense (sysctl, ifconfig; read-only)
#   computers  each connected Hands agent (PowerShell on Windows, zsh on Mac, bash on Linux), hidden window
import json, os, re, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor

import vault

KEY = os.path.join(vault.DATA, "ssh", "id_ed25519")
PVE = os.environ.get("JARVIS_PVE", "").strip()
ROUTER = os.environ.get("JARVIS_ROUTER", "").strip()
SELF = "self"                                    # node name of the computer the assistant runs on
ROUTER_NODE = "router"

TEL = {"nodes": {}, "at": 0, "errors": {}, "pve_host": ""}
LOCK = threading.Lock()
HIST_N = 90                                      # 15 min of 10-second samples


def host_of(target):
    return target.split("@", 1)[-1].split(":")[0] if target else ""


def node(name):
    with LOCK:
        return TEL["nodes"].setdefault(name, {"name": name, "live": {}, "inv": {}, "hist": {}, "live_at": 0, "inv_at": 0})


def put_live(name, live, **extra):
    n = node(name)
    with LOCK:
        n["live"] = {k: v for k, v in live.items() if v is not None}; n["live_at"] = time.time(); n.update(extra)
        for k in ("cpu_temp", "cpu_pct", "gpu_temp", "mem_pct"):
            v = live.get(k)
            if isinstance(v, (int, float)):
                h = n["hist"].setdefault(k, []); h.append(round(v, 1)); del h[:-HIST_N]


def put_inv(name, inv, **extra):
    n = node(name)
    with LOCK:
        n["inv"].update({k: v for k, v in inv.items() if v not in (None, "", [])}); n["inv_at"] = time.time(); n.update(extra)


def err(src, e):
    with LOCK: TEL["errors"][src] = (time.strftime("%H:%M:%S ") + str(e))[:200] if e else None


def ssh(host, cmd, timeout=40):
    if not host: raise RuntimeError("not configured")
    if not os.path.exists(KEY): raise RuntimeError("the assistant has no SSH key yet")
    r = subprocess.run(["ssh", "-i", KEY, "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "StrictHostKeyChecking=accept-new",
                        "-o", "UserKnownHostsFile=" + os.path.join(vault.DATA, "ssh", "known_hosts"), host, cmd],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode == 255: raise RuntimeError("SSH to %s failed: %s" % (host_of(host), (r.stderr or "").strip()[-120:]))
    return r.stdout


def snapshot():
    with LOCK:
        return json.loads(json.dumps({"at": TEL["at"], "nodes": TEL["nodes"], "pve_host": TEL["pve_host"],
                                      "errors": {k: v for k, v in TEL["errors"].items() if v}}))


def _sec(txt):
    out, cur = {}, None
    for ln in txt.splitlines():
        if ln.startswith("@@"): cur = ln[2:].strip(); out[cur] = []; continue
        if cur: out[cur].append(ln)
    return {k: "\n".join(v) for k, v in out.items()}


def nics_from_ipj(js, skip=("lo",)):
    out = []
    for i in json.loads(js or "[]"):
        n = i.get("ifname", "")
        if n in skip or n.startswith(("veth", "fwbr", "fwpr", "fwln", "tap", "docker", "br-")): continue
        ips = [a["local"] for a in i.get("addr_info", []) if a.get("family") == "inet"]
        out.append({"name": n, "mac": i.get("address"), "ip": ", ".join(ips), "up": "UP" in i.get("flags", []),
                    "kind": i.get("link_type"), "master": i.get("master")})
    return out


# ------------------------------------------------------------------ the assistant's own computer
_prev = {}


def _cpu_pct(key, idle, total):
    p = _prev.get(key); _prev[key] = (idle, total)
    if not p or total == p[1]: return None
    return round(100 * (1 - (idle - p[0]) / (total - p[1])), 1)


def _hwmon_cpu():
    import glob
    vals = []
    for h in glob.glob("/sys/class/hwmon/hwmon*"):
        try: n = open(h + "/name").read().strip()
        except Exception: continue
        if n not in ("k10temp", "zenpower", "coretemp", "cpu_thermal", "acpitz"): continue
        for f in glob.glob(h + "/temp*_input"):
            try: vals.append(int(open(f).read()) / 1000)
            except Exception: pass
    return round(max(vals), 1) if vals else None


def self_live():
    f = open("/proc/stat").readline().split()[1:]; v = list(map(int, f))
    mi = dict(re.findall(r"^(\w+):\s+(\d+)", open("/proc/meminfo").read(), re.M))
    tot, av = int(mi["MemTotal"]) / 2**20, int(mi["MemAvailable"]) / 2**20
    g = []
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw,fan.speed",
                            "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
        for ln in r.stdout.strip().splitlines():
            p = [x.strip() for x in ln.split(",")]
            num = lambda x: float(x) if re.fullmatch(r"[0-9.]+", x) else None
            g.append({"name": p[0], "temp": num(p[1]), "util": num(p[2]), "mem_used_mb": num(p[3]), "mem_total_mb": num(p[4]),
                      "power_w": num(p[5]), "fan_pct": num(p[6])})
    except Exception: pass
    put_live(SELF, {"cpu_pct": _cpu_pct("self", v[3] + v[4], sum(v)), "mem_used_gb": round(tot - av, 1), "mem_total_gb": round(tot, 1),
                    "mem_pct": round(100 * (tot - av) / tot, 1), "gpus": g, "gpu_temp": g[0]["temp"] if g else None, "cpu_temp": _hwmon_cpu(),
                    "load": open("/proc/loadavg").read().split()[:3], "uptime_s": int(float(open("/proc/uptime").read().split()[0]))}, kind="self")


def self_inventory():
    cpu = re.search(r"model name\s*:\s*(.*)", open("/proc/cpuinfo").read())
    try: info = json.load(open(os.environ.get("JARVIS_INSTALL_INFO", "/etc/assistant/install.json")))
    except Exception: info = {}
    hw = info.get("hardware", {})
    put_inv(SELF, {"cpu_model": cpu and cpu.group(1), "os": hw.get("os"), "cores": "%s threads" % os.cpu_count(),
                   "ram_gb": hw.get("ram_gb"), "gpus": [x.get("name") for x in hw.get("gpus", [])], "deployed": info.get("target")}, kind="self")


# ------------------------------------------------------------------ Proxmox host + VMs
_vmprev = {}
PVE_LIVE = ("hostname; echo '@@'; pvesh get /cluster/resources --type vm --output-format json; echo '@@'; "
            "pvesh get /nodes/$(hostname)/status --output-format json; echo '@@'; "
            "for h in /sys/class/hwmon/hwmon*; do n=$(cat $h/name 2>/dev/null); for f in $h/temp*_input; do [ -f $f ] && echo \"$n $(cat $f)\"; done; done")


def pve_name():
    return TEL["pve_host"] or "Proxmox"


def pve_live():
    out = ssh(PVE, PVE_LIVE).split("@@")
    TEL["pve_host"] = out[0].strip() or "Proxmox"
    vms = json.loads(out[1]); host = json.loads(out[2]) if len(out) > 2 and out[2].strip() else {}
    for v in vms:
        if v.get("type") != "qemu": continue
        name = v.get("name") or "VM %s" % v.get("vmid")
        run = v.get("status") == "running"
        k, now = v.get("vmid"), time.time(); prev = _vmprev.get(k)
        _vmprev[k] = (now, v.get("netin", 0), v.get("netout", 0), v.get("diskread", 0), v.get("diskwrite", 0))
        rate = lambda i, m: round(max(0, (_vmprev[k][i] - prev[i]) / (now - prev[0])) * m, 2) if prev and run and now - prev[0] > 1 else None
        put_live(name, {"running": run, "cpu_pct": round(100 * v.get("cpu", 0), 1) if run else 0, "vcpus": v.get("maxcpu"),
                        "mem_used_gb": round(v.get("mem", 0) / 2**30, 2) if run else 0, "mem_total_gb": round(v.get("maxmem", 0) / 2**30, 1),
                        "mem_pct": min(100.0, round(100 * v["mem"] / v["maxmem"], 1)) if run and v.get("maxmem") else None,
                        "uptime_s": v.get("uptime"), "disk_gb": round(v.get("maxdisk", 0) / 2**30),
                        "net_in_mbps": rate(1, 8e-6), "net_out_mbps": rate(2, 8e-6), "disk_r_mbs": rate(3, 1e-6), "disk_w_mbs": rate(4, 1e-6)},
                 kind="vm", vmid=str(v.get("vmid")), host=pve_name())
    temps = {}
    for ln in (out[3] if len(out) > 3 else "").splitlines():
        p = ln.split()
        if len(p) == 2 and p[1].isdigit(): temps.setdefault(p[0], []).append(int(p[1]) / 1000)
    cpu_t = max(temps.get("k10temp") or temps.get("zenpower") or temps.get("coretemp") or [0]) or None
    nvme_t = max(temps.get("nvme") or [0]) or None
    cpu = host.get("cpu"); mem = host.get("memory") or {}
    put_live(pve_name(), {"cpu_pct": round(100 * cpu, 1) if cpu is not None else None, "cpu_temp": round(cpu_t, 1) if cpu_t else None,
                          "nvme_temp": round(nvme_t, 1) if nvme_t else None, "uptime_s": host.get("uptime"),
                          "mem_used_gb": round(mem.get("used", 0) / 2**30, 1) if mem else None, "mem_total_gb": round(mem.get("total", 0) / 2**30, 1) if mem else None,
                          "mem_pct": round(100 * mem["used"] / mem["total"], 1) if mem.get("total") else None,
                          "load": host.get("loadavg"), "kernel": (host.get("kversion") or "")[:60]}, kind="host")


PVE_INV = r"""
echo '@@host'; lscpu | grep -E '^(Model name|Socket|Core|Thread|CPU\(s\))'; cat /sys/class/dmi/id/board_vendor /sys/class/dmi/id/board_name /sys/class/dmi/id/bios_version 2>/dev/null
echo '@@mem'; grep MemTotal /proc/meminfo
echo '@@pci'; lspci -mm | grep -iE 'vga|3d controller|ethernet|network|non-volatile|sata|raid'
echo '@@disks'; lsblk -J -d -b -o NAME,MODEL,SIZE,ROTA,TRAN
echo '@@links'; ip -j addr
echo '@@vms'; for f in /etc/pve/qemu-server/*.conf; do echo "##$(basename $f .conf)"; qm config $(basename $f .conf); done
"""


def pve_inventory():
    s = _sec(ssh(PVE, PVE_INV, 90))
    h = dict(re.findall(r"^([^:]+):\s+(.*)$", s.get("host", ""), re.M))
    tail = [l for l in s.get("host", "").splitlines() if ":" not in l]
    mem_kb = int((re.findall(r"\d+", s.get("mem", "0")) or ["0"])[0])
    pci = [" ".join(re.findall(r'"([^"]*)"', l)[1:3]) + " (" + re.findall(r'"([^"]*)"', l)[0] + ")" for l in s.get("pci", "").splitlines() if l.count('"') >= 6]
    gpus = [p for p in pci if re.search(r"vga|3d controller", p, re.I)]
    disks = [{"name": d["name"], "model": (d.get("model") or "").strip(), "size_gb": round(int(d["size"]) / 1e9),
              "type": "HDD" if d.get("rota") else ("NVMe" if d.get("tran") == "nvme" else "SSD")}
             for d in json.loads(s.get("disks") or '{"blockdevices":[]}')["blockdevices"] if not d["name"].startswith(("zd", "loop", "sr"))]
    put_inv(pve_name(), {"cpu_model": h.get("Model name"), "cores": "%s cores / %s threads" % (int(h.get("Core(s) per socket", 0)) * int(h.get("Socket(s)", 1)), h.get("CPU(s)")),
                         "board": " ".join(tail[:2]), "bios": tail[2] if len(tail) > 2 else None, "ram_gb": round(mem_kb / 2**20, 1),
                         "gpus": gpus, "pci": [p for p in pci if p not in gpus],
                         "disks": disks, "nics": nics_from_ipj(s.get("links")), "os": "Proxmox VE"}, kind="host")
    for blk in s.get("vms", "").split("##")[1:]:
        lines = blk.splitlines(); vmid = lines[0].strip(); cfg = dict(re.findall(r"^([a-z0-9_]+): (.*)$", "\n".join(lines[1:]), re.M))
        name = cfg.get("name", "VM " + vmid)
        nics = []
        for k, v in sorted(cfg.items()):
            if re.fullmatch(r"net\d+", k):
                m = re.match(r"([a-z0-9]+)=([0-9A-Fa-f:]{17})", v)
                br = re.search(r"bridge=([^,]+)", v)
                nics.append({"name": k, "model": m and m.group(1), "mac": m and m.group(2).lower(), "bridge": br and br.group(1)})
        disks = []
        for k, v in sorted(cfg.items()):
            if re.fullmatch(r"(scsi|virtio|sata|ide|nvme)\d+", k) and "media=cdrom" not in v:
                sz = re.search(r"size=([0-9.]+[KMGT]?)", v); disks.append({"name": k, "model": v.split(",")[0][:60], "size": sz and sz.group(1)})
        pt = [v.split(",")[0] for k, v in sorted(cfg.items()) if k.startswith("hostpci")]
        put_inv(name, {"vmid": vmid, "cores": "%s vCPU (%s)" % (int(cfg.get("cores", 1)) * int(cfg.get("sockets", 1)), cfg.get("cpu", "default")),
                       "ram_gb": round(int(cfg.get("memory", 0)) / 1024, 1), "os_type": cfg.get("ostype"), "nics": nics, "disks": disks,
                       "passthrough": pt, "onboot": cfg.get("onboot") == "1", "host": pve_name()},
                kind="vm", vmid=vmid, host=pve_name())


# ------------------------------------------------------------------ router (pfSense or OPNsense, FreeBSD)
def router_kind():
    n = node(ROUTER_NODE)
    return (n["inv"].get("os") or "").split(" ")[0] or "router"


def router_live():
    out = ssh(ROUTER, "sysctl -n vm.loadavg; sysctl -n dev.cpu.0.temperature 2>/dev/null || echo -; sysctl -n kern.boottime; "
                      "sysctl -n hw.physmem; sysctl -n vm.stats.vm.v_free_count vm.stats.vm.v_inactive_count hw.pagesize", 20).splitlines()
    temp = re.match(r"([0-9.]+)", out[1]) if len(out) > 1 else None
    boot = re.search(r"sec = (\d+)", out[2]) if len(out) > 2 else None
    phys, free, inact, pg = (int(x) for x in out[3:7]) if len(out) >= 7 else (0, 0, 0, 0)
    used = (phys - (free + inact) * pg) / 2**30 if phys else None
    put_live(ROUTER_NODE, {"load": out[0].strip("{} ").split()[:3] if out else None, "cpu_temp": float(temp.group(1)) if temp else None,
                           "uptime_s": int(time.time() - int(boot.group(1))) if boot else None, "mem_total_gb": round(phys / 2**30, 1) if phys else None,
                           "mem_used_gb": round(used, 1) if used else None, "mem_pct": round(100 * used / (phys / 2**30), 1) if used else None},
             kind="router")


def router_inventory():
    out = ssh(ROUTER, "sysctl -n hw.model hw.ncpu hw.physmem; uname -r; "
                      "if [ -f /etc/version ] && [ -d /etc/inc ]; then echo \"pfSense $(cat /etc/version)\"; "
                      "elif command -v opnsense-version >/dev/null; then echo \"OPNsense $(opnsense-version -v)\"; else echo FreeBSD; fi; "
                      "echo @@; ifconfig -a", 20)
    head, _, ifc = out.partition("@@")
    h = head.strip().splitlines()
    nics, cur = [], None
    for ln in ifc.splitlines():
        m = re.match(r"^([a-z0-9_.]+): flags=\S+<([^>]*)>", ln)
        if m:
            cur = {"name": m.group(1), "up": "UP" in m.group(2).split(","), "ip": "", "mac": None}
            if not cur["name"].startswith(("lo", "pflog", "pfsync", "enc", "tun_wg", "ovpn", "wg")): nics.append(cur)
            continue
        if cur is None: continue
        m = re.search(r"ether ([0-9a-f:]{17})", ln)
        if m: cur["mac"] = m.group(1)
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", ln)
        if m: cur["ip"] = (cur["ip"] + ", " if cur["ip"] else "") + m.group(1)
        m = re.search(r"description: (.*)", ln)
        if m: cur["desc"] = m.group(1).strip()
        m = re.search(r"media: (.*)", ln)
        if m: cur["speed"] = m.group(1).strip()[:50]
    put_inv(ROUTER_NODE, {"cpu_model": h[0] if h else None, "cores": (h[1] + " threads") if len(h) > 1 else None,
                          "ram_gb": round(int(h[2]) / 2**30, 1) if len(h) > 2 and h[2].isdigit() else None,
                          "os": "%s (FreeBSD %s)" % (h[4] if len(h) > 4 else "FreeBSD", h[3] if len(h) > 3 else "?"),
                          "nics": [n for n in nics if n["mac"] or n["ip"]]}, kind="router")


# ------------------------------------------------------------------ Hands computers (Windows / Mac / Linux)
WIN_LIVE = r"""$ErrorActionPreference='SilentlyContinue'
$c=(Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average
$o=Get-CimInstance Win32_OperatingSystem
$t=$null; try { $t=(Get-CimInstance -Namespace root/wmi MSAcpi_ThermalZoneTemperature -ErrorAction Stop | ForEach-Object { $_.CurrentTemperature/10-273.15 } | Measure-Object -Maximum).Maximum } catch {}
$g=@(); if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) { $g=@(nvidia-smi --query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits) }
$b=Get-CimInstance Win32_Battery | Select-Object -First 1
[ordered]@{cpu=$c; mem_total_kb=$o.TotalVisibleMemorySize; mem_free_kb=$o.FreePhysicalMemory; temp=$t; gpu=$g; up=[int]((Get-Date)-$o.LastBootUpTime).TotalSeconds;
 battery=$(if ($b) { $b.EstimatedChargeRemaining } else { $null }); charging=$(if ($b) { $b.BatteryStatus -eq 2 } else { $null }) } | ConvertTo-Json -Compress"""

WIN_INV = r"""$ErrorActionPreference='SilentlyContinue'
$cs=Get-CimInstance Win32_ComputerSystem; $os=Get-CimInstance Win32_OperatingSystem; $bb=Get-CimInstance Win32_BaseBoard; $bi=Get-CimInstance Win32_BIOS
[ordered]@{model="$($cs.Manufacturer) $($cs.Model)"; os="$($os.Caption) ($($os.Version))"; board="$($bb.Manufacturer) $($bb.Product)"; bios=$bi.SMBIOSBIOSVersion;
 cpu=(@(Get-CimInstance Win32_Processor | ForEach-Object { "$($_.Name.Trim()) ($($_.NumberOfCores) cores / $($_.NumberOfLogicalProcessors) threads)" }) -join '; ');
 ram_gb=[math]::Round($cs.TotalPhysicalMemory/1GB,1);
 ram=@(Get-CimInstance Win32_PhysicalMemory | ForEach-Object { "$([math]::Round($_.Capacity/1GB)) GB $($_.Manufacturer) $("$($_.PartNumber)".Trim()) @ $($_.ConfiguredClockSpeed) MHz" });
 gpus=@(Get-CimInstance Win32_VideoController | ForEach-Object { $_.Name });
 disks=@(Get-CimInstance Win32_DiskDrive | ForEach-Object { "$($_.Model) - $([math]::Round($_.Size/1e9)) GB" });
 nics=@(Get-NetAdapter | Where-Object { $_.MacAddress } | ForEach-Object { [ordered]@{name=$_.Name; model=$_.InterfaceDescription; mac=($_.MacAddress -replace '-',':').ToLower();
   ip=(@(Get-NetIPAddress -InterfaceIndex $_.ifIndex -AddressFamily IPv4).IPAddress -join ', '); speed="$($_.LinkSpeed)"; up=($_.Status -eq 'Up')} })
} | ConvertTo-Json -Compress -Depth 4"""

LINUX_PY = r"""python3 - <<'EOF'
import glob, json, os, re, shutil, subprocess, time
mode = "MODE"
def rd(p):
    try: return open(p).read().strip()
    except Exception: return ""
def sh(c, t=60):
    try: return subprocess.run(c, shell=True, capture_output=True, text=True, timeout=t).stdout
    except Exception: return ""
def num(x):
    try: return float(x)
    except Exception: return None
def temps():
    out = {}
    for h in glob.glob("/sys/class/hwmon/hwmon*"):
        n = rd(h + "/name")
        for f in glob.glob(h + "/temp*_input"):
            v = num(rd(f))
            if v is None or v <= 0: continue
            out.setdefault(n, []).append((rd(f[:-6] + "_label"), v / 1000))
    return out
def pick(H, names, labels=None):
    vals = []
    for n in names:
        for lab, v in H.get(n, []):
            if not labels or lab in labels: vals.append(v)
    return round(max(vals), 1) if vals else None
def gpus(H):
    g = []
    if shutil.which("nvidia-smi"):
        for ln in sh("nvidia-smi --query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits").splitlines():
            p = [x.strip() for x in ln.split(",")]
            if len(p) >= 5: g.append({"name": p[0], "temp": num(p[1]), "util": num(p[2]), "mem_used_mb": num(p[3]), "mem_total_mb": num(p[4])})
    for card in sorted(glob.glob("/sys/class/drm/card[0-9]")):
        dev = card + "/device"
        if rd(dev + "/vendor") != "0x1002": continue
        t = None
        for h in glob.glob(dev + "/hwmon/hwmon*"):
            for f in sorted(glob.glob(h + "/temp*_input")):
                if rd(f[:-6] + "_label") in ("edge", "junction", ""): t = max(t or 0, (num(rd(f)) or 0) / 1000)
        vu, vt = num(rd(dev + "/mem_info_vram_used")), num(rd(dev + "/mem_info_vram_total"))
        name = (sh("lspci -s %s 2>/dev/null" % os.path.basename(os.path.realpath(dev))).split(": ", 1) + [""])[1].strip() or "AMD GPU"
        g.append({"name": name, "temp": round(t, 1) if t else None, "util": num(rd(dev + "/gpu_busy_percent")),
                  "mem_used_mb": round(vu / 2**20) if vu else None, "mem_total_mb": round(vt / 2**20) if vt else None})
    return g
if mode == "live":
    def cpu():
        return [int(x) for x in rd("/proc/stat").splitlines()[0].split()[1:]]
    a = cpu(); time.sleep(1); b = cpu(); d = [y - x for x, y in zip(a, b)]
    tot = sum(d) or 1; idle = d[3] + (d[4] if len(d) > 4 else 0)
    mi = dict((l.split(":")[0], int(l.split()[1])) for l in rd("/proc/meminfo").splitlines() if len(l.split()) > 1)
    H = temps(); g = gpus(H)
    ct = (pick(H, ["k10temp", "zenpower"], ["Tctl", "Tdie"]) or pick(H, ["coretemp"], ["Package id 0"]) or pick(H, ["k10temp", "zenpower", "coretemp"])
          or pick(H, ["cpu_thermal", "acpitz", "thinkpad"]))
    bat = sorted(glob.glob("/sys/class/power_supply/BAT*"))
    print(json.dumps({"cpu": round(100 * (1 - idle / tot), 1), "mem_total_kb": mi.get("MemTotal"), "mem_avail_kb": mi.get("MemAvailable"),
                      "cpu_temp": ct, "gpus": g, "nvme": pick(H, ["nvme"], ["Composite"]) or pick(H, ["nvme"]), "disk": pick(H, ["drivetemp"]),
                      "up": int(float(rd("/proc/uptime").split()[0])), "load": rd("/proc/loadavg").split()[:3],
                      "battery": int(rd(bat[0] + "/capacity")) if bat and rd(bat[0] + "/capacity") else None,
                      "charging": (rd(bat[0] + "/status") in ("Charging", "Full")) if bat else None}))
elif mode == "inv":
    dmi = lambda k: rd("/sys/class/dmi/id/" + k)
    rel = dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', rd("/etc/os-release"), re.M))
    ci = rd("/proc/cpuinfo")
    model = (re.findall(r"^model name\s*:\s*(.*)$", ci, re.M) or ["?"])[0]
    cores = len(set(zip(re.findall(r"^physical id\s*:\s*(\d+)$", ci, re.M), re.findall(r"^core id\s*:\s*(\d+)$", ci, re.M)))) or None
    threads = len(re.findall(r"^processor\s*:", ci, re.M))
    mt = int((re.findall(r"^MemTotal:\s*(\d+)", rd("/proc/meminfo"), re.M) or ["0"])[0]) / 2**20
    gl = [x.split('"')[3] + " " + x.split('"')[5] if x.count('"') >= 6 else x for x in sh("lspci -mm 2>/dev/null").splitlines() if re.search(r'"(VGA|3D|Display)', x)]
    gl = [re.sub(r"\s+", " ", x.replace("Advanced Micro Devices, Inc. [AMD/ATI]", "AMD").replace("NVIDIA Corporation", "NVIDIA")).strip() for x in gl]
    disks = []
    for ln in sh("lsblk -dn -b -o name,size,type,model 2>/dev/null").splitlines():
        p = ln.split(None, 3)
        if len(p) >= 3 and p[2] == "disk" and not re.match(r"(zram|loop|ram)", p[0]): disks.append("%s - %d GB" % ((p[3] if len(p) > 3 else p[0]).strip(), int(p[1]) / 1e9))
    ips = {}
    for ln in sh("ip -4 -o addr 2>/dev/null").splitlines():
        p = ln.split()
        if len(p) > 3: ips[p[1]] = p[3].split("/")[0]
    nics = []
    for n in sorted(os.listdir("/sys/class/net")):
        b = "/sys/class/net/" + n
        if n == "lo" or not os.path.exists(b + "/device"): continue
        sp = num(rd(b + "/speed"))
        nics.append({"name": n, "model": "Wi-Fi" if os.path.exists(b + "/wireless") else "Ethernet", "mac": rd(b + "/address"), "ip": ips.get(n, ""),
                     "speed": ("%d Mbps" % sp) if sp and sp > 0 else "", "up": rd(b + "/operstate") == "up"})
    print(json.dumps({"model": " ".join(x for x in [dmi("sys_vendor"), dmi("product_name")] if x and "filled" not in x.lower()),
                      "board": " ".join(x for x in [dmi("board_vendor"), dmi("board_name")] if x), "bios": dmi("bios_version"),
                      "os": "%s (kernel %s)" % (rel.get("PRETTY_NAME", "Linux"), os.uname().release),
                      "cpu": "%s (%s%d threads)" % (model, ("%d cores / " % cores) if cores else "", threads), "ram_gb": round(mt, 1),
                      "ram": ["%d GB" % round(mt)], "gpus": gl, "disks": disks, "nics": nics}))
else:  # fw
    dmi = lambda k: rd("/sys/class/dmi/id/" + k)
    rel = dict(re.findall(r'^(\w+)="?([^"\n]*)"?$', rd("/etc/os-release"), re.M))
    items = [[rel.get("NAME", "Linux"), rel.get("PRETTY_NAME") or rel.get("VERSION_ID", "")], ["Kernel", os.uname().release],
             ["BIOS", " · ".join(x for x in [dmi("bios_vendor"), dmi("bios_version"), dmi("bios_date")] if x)]]
    nv = (sh("nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null").splitlines() or [""])[0].strip() if shutil.which("nvidia-smi") else ""
    if re.match(r"^\d+\.\d+", nv): items.append(["NVIDIA driver", nv])
    mesa = re.search(r"Mesa ([\d.]+)", sh("glxinfo -B 2>/dev/null") + sh("pacman -Q mesa 2>/dev/null").replace("mesa ", "Mesa "))
    if mesa: items.append(["Mesa (graphics)", mesa.group(1)])
    for ln in sh("lsblk -dn -o model,rev,type 2>/dev/null").splitlines():
        p = ln.rsplit(None, 2)
        if len(p) == 3 and p[2] == "disk" and p[1]: items.append(["Disk " + p[0].strip(), "firmware " + p[1]])
    ups, how = None, ""
    if shutil.which("pacman"):
        how = "Arch packages: run 'sudo pacman -Syu'. A new kernel needs a restart."
        if shutil.which("checkupdates"): out = sh("checkupdates 2>/dev/null", 180)
        else: out = sh("pacman -Qu 2>/dev/null"); how += " (pacman-contrib isn't installed, so this list is from the last sync)"
        ups = [l.split()[0] + " " + l.split()[-1] for l in out.splitlines() if l.strip() and len(l.split()) >= 2]
    elif shutil.which("apt"):
        how = "Run 'sudo apt update && sudo apt upgrade'."
        ups = [l.split("/")[0] for l in sh("apt list --upgradable 2>/dev/null").splitlines() if "/" in l]
    elif shutil.which("dnf"):
        how = "Run 'sudo dnf upgrade'."
        ups = [l.split()[0] for l in sh("dnf -q check-update 2>/dev/null", 180).splitlines() if l and not l.startswith((" ", "Last", "Obsoleting")) and len(l.split()) == 3]
    if shutil.which("flatpak"):
        fl = [l.strip() for l in sh("flatpak remote-ls --updates --columns=application 2>/dev/null", 120).splitlines() if l.strip()]
        if fl: ups = (ups or []) + ["flatpak " + x for x in fl]; how += " Flatpaks: 'flatpak update'."
    if shutil.which("fwupdmgr"):
        try:
            j = json.loads(sh("fwupdmgr get-updates --json 2>/dev/null", 120) or "{}")
            fw = ["firmware %s -> %s" % (d.get("Name"), (d.get("Releases") or [{}])[0].get("Version")) for d in j.get("Devices", []) if d.get("Releases")]
            if fw: ups = (ups or []) + fw; how += " Device firmware: 'fwupdmgr update'."
        except Exception: pass
    print(json.dumps({"items": [i for i in items if i[1]], "updates": ups, "how": how}))
EOF"""


MAC_PY = r"""python3 - <<'EOF'
import json, re, subprocess
def sh(c):
    try: return subprocess.run(c, shell=True, capture_output=True, text=True, timeout=40).stdout
    except Exception: return ""
mode = "MODE"
if mode == "live":
    top = sh("top -l 2 -n 0 -s 1 | grep 'CPU usage' | tail -1")
    m = re.search(r"([0-9.]+)% idle", top)
    vm = sh("vm_stat"); pg = int(re.search(r"page size of (\d+)", vm).group(1)) if "page size" in vm else 4096
    v = {k.strip(): int(x) for k, x in re.findall(r"^(.*?):\s+(\d+)\.", vm, re.M)}
    total = int(sh("sysctl -n hw.memsize") or 0)
    used = (v.get("Pages active", 0) + v.get("Pages wired down", 0) + v.get("Pages occupied by compressor", 0)) * pg
    boot = re.search(r"sec = (\d+)", sh("sysctl -n kern.boottime"))
    import time
    print(json.dumps({"cpu": round(100 - float(m.group(1)), 1) if m else None, "mem_total": total, "mem_used": used,
                      "up": int(time.time() - int(boot.group(1))) if boot else None, "load": sh("sysctl -n vm.loadavg").strip("{} \n").split()[:3]}))
else:
    hw = json.loads(sh("system_profiler -json SPHardwareDataType SPDisplaysDataType SPStorageDataType") or "{}")
    h = (hw.get("SPHardwareDataType") or [{}])[0]
    gpus = [g.get("sppci_model") or g.get("_name") for g in hw.get("SPDisplaysDataType", [])]
    disks = sorted({"%s - %d GB" % (d.get("physical_drive", {}).get("device_name", d.get("_name")), (d.get("size_in_bytes") or 0) / 1e9) for d in hw.get("SPStorageDataType", [])})
    nics, cur = [], None
    for ln in sh("ifconfig -a").splitlines():
        m = re.match(r"^([a-z0-9]+): flags=\S+<([^>]*)>", ln)
        if m:
            cur = {"name": m.group(1), "up": "UP" in m.group(2).split(","), "ip": "", "mac": None}
            if re.match(r"(en|eth|bridge)\d", cur["name"]): nics.append(cur)
            continue
        if cur is None: continue
        m = re.search(r"ether ([0-9a-f:]{17})", ln)
        if m: cur["mac"] = m.group(1)
        m = re.search(r"inet (\d+\.\d+\.\d+\.\d+)", ln)
        if m: cur["ip"] = m.group(1)
        m = re.search(r"media: (.*)", ln)
        if m: cur["speed"] = m.group(1).strip()[:40]
    sw = sh("sw_vers -productName").strip() + " " + sh("sw_vers -productVersion").strip()
    print(json.dumps({"model": h.get("machine_name", "") + " " + h.get("machine_model", ""), "os": sw,
                      "cpu": "%s (%s)" % (h.get("chip_type") or h.get("cpu_type", ""), h.get("number_processors", "")),
                      "ram": h.get("physical_memory"), "gpus": gpus, "disks": disks, "nics": [n for n in nics if n["mac"]]}))
EOF"""


def agent_shell(hub, d, name, cmd, timeout=40):
    r = hub.call(d, "run_shell", {"machine": name, "command": cmd, "timeout": timeout})
    if r.get("isError"): raise RuntimeError(r["content"][0]["text"][:150])
    txt = r["content"][0]["text"]
    return json.loads(txt[txt.index("{"):txt.rindex("}") + 1])


def agent_live(hub, d, name, os_):
    if os_ == "windows":
        j = agent_shell(hub, d, name, WIN_LIVE)
        tot, free = (j.get("mem_total_kb") or 0) / 2**20, (j.get("mem_free_kb") or 0) / 2**20
        g = []
        for ln in j.get("gpu") or []:
            p = [x.strip() for x in str(ln).split(",")]
            if len(p) >= 5: g.append({"name": p[0], "temp": float(p[1]), "util": float(p[2]), "mem_used_mb": float(p[3]), "mem_total_mb": float(p[4])})
        put_live(name, {"cpu_pct": j.get("cpu"), "mem_used_gb": round(tot - free, 1), "mem_total_gb": round(tot, 1),
                        "mem_pct": round(100 * (tot - free) / tot, 1) if tot else None, "cpu_temp": round(j["temp"], 1) if j.get("temp") else None,
                        "gpus": g, "gpu_temp": g[0]["temp"] if g else None, "uptime_s": j.get("up"), "battery": j.get("battery"), "charging": j.get("charging")},
                 kind="computer")
    elif os_ == "linux":
        j = agent_shell(hub, d, name, LINUX_PY.replace("MODE", "live"))
        tot, av = (j.get("mem_total_kb") or 0) / 2**20, (j.get("mem_avail_kb") or 0) / 2**20
        g = j.get("gpus") or []
        put_live(name, {"cpu_pct": j.get("cpu"), "mem_used_gb": round(tot - av, 1), "mem_total_gb": round(tot, 1),
                        "mem_pct": round(100 * (tot - av) / tot, 1) if tot else None, "cpu_temp": j.get("cpu_temp"),
                        "gpus": g, "gpu_temp": next((x["temp"] for x in g if x.get("temp")), None), "nvme_temp": j.get("nvme"),
                        "hottest_disk": j.get("disk"), "uptime_s": j.get("up"), "load": j.get("load"),
                        "battery": j.get("battery"), "charging": j.get("charging")}, kind="computer")
    else:
        j = agent_shell(hub, d, name, MAC_PY.replace("MODE", "live"))
        tot, used = (j.get("mem_total") or 0) / 2**30, (j.get("mem_used") or 0) / 2**30
        put_live(name, {"cpu_pct": j.get("cpu"), "mem_used_gb": round(used, 1), "mem_total_gb": round(tot, 1),
                        "mem_pct": round(100 * used / tot, 1) if tot else None, "uptime_s": j.get("up"), "load": j.get("load")}, kind="computer")


def agent_inventory(hub, d, name, os_):
    if os_ == "windows":
        j = agent_shell(hub, d, name, WIN_INV, 90)
        put_inv(name, {"model": j.get("model"), "os": j.get("os"), "board": j.get("board"), "bios": j.get("bios"), "cpu_model": j.get("cpu"),
                       "ram_gb": j.get("ram_gb"), "ram": j.get("ram"), "gpus": j.get("gpus"), "disks": j.get("disks"), "nics": j.get("nics")}, kind="computer")
    elif os_ == "linux":
        j = agent_shell(hub, d, name, LINUX_PY.replace("MODE", "inv"), 90)
        put_inv(name, {k: j.get(k2) for k, k2 in (("model", "model"), ("os", "os"), ("board", "board"), ("bios", "bios"), ("cpu_model", "cpu"),
                                                  ("ram_gb", "ram_gb"), ("ram", "ram"), ("gpus", "gpus"), ("disks", "disks"), ("nics", "nics"))}, kind="computer")
    else:
        j = agent_shell(hub, d, name, MAC_PY.replace("MODE", "inv"), 90)
        put_inv(name, {"model": j.get("model"), "os": j.get("os"), "cpu_model": j.get("cpu"), "ram": j.get("ram"), "gpus": j.get("gpus"),
                       "disks": j.get("disks"), "nics": j.get("nics")}, kind="computer")


# ------------------------------------------------------------------ scheduler
def _every(src, fn, sec, first=0):
    def loop():
        time.sleep(first)
        while True:
            t = time.time()
            try: fn(); err(src, None)
            except Exception as e: err(src, e)
            with LOCK: TEL["at"] = time.time()
            time.sleep(max(1, sec - (time.time() - t)))
    threading.Thread(target=loop, daemon=True, name="tel-" + src).start()


def start(hub):
    _every("self", self_live, 10)
    _every("self-inventory", self_inventory, 3600, 3)
    if PVE:
        _every("proxmox", pve_live, 20, 2)
        _every("proxmox-inventory", pve_inventory, 900, 6)
    if ROUTER:
        _every("router", router_live, 60, 4)
        _every("router-inventory", router_inventory, 3600, 8)

    def agents():                 # each connected computer: live every 30 s, parts list every 30 min (only while online)
        last_inv = {}
        while True:
            try:
                d = hub.load()
                with ThreadPoolExecutor(4) as ex:
                    for name, m in d["machines"].items():
                        if not hub.online(name) or hub.st(name)["info"].get("paused"): continue
                        def job(name=name, os_=m.get("os")):
                            try:
                                agent_live(hub, d, name, os_)
                                if time.time() - last_inv.get(name, 0) > 1800:
                                    agent_inventory(hub, d, name, os_); last_inv[name] = time.time()
                                err("agent:" + name, None)
                            except Exception as e: err("agent:" + name, e)
                        ex.submit(job)
            except Exception as e: err("agents", e)
            time.sleep(30)
    threading.Thread(target=agents, daemon=True, name="tel-agents").start()
