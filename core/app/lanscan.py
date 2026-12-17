#!/usr/bin/env python3
"""lanscan: the network map's eyes on your home network (Linux only, optional).

The core container lives on Docker's own network, where it can ping your devices but can't see their MAC addresses,
hear UPnP announcements or send Wake-on-LAN broadcasts. This small helper runs from the same image on the HOST's
network (docker-compose.lan.yml) and does only those three things, writing plain results into the shared data volume:
  /data/lan/neigh.json   every 60 s: {ip: [mac, alive]} after a ping sweep of JARVIS_LAN, plus this computer's own
                         addresses and the default gateway (your router)
  /data/lan/ssdp.json    every 10 min: UPnP description URLs that answered a discovery shout
  /data/lan/wake/*.json  Wake-on-LAN requests from the map (written by the core, sent here, then deleted)
It opens no ports, changes nothing on the network and needs no keys.
"""
import ipaddress, json, os, re, socket, subprocess, time
from concurrent.futures import ThreadPoolExecutor

DIR = os.path.join(os.environ.get("JARVIS_DATA", "/data"), "lan")
LAN = os.environ.get("JARVIS_LAN", "")
PROBE_PORTS = (22, 445, 3389, 5900, 8006, 80, 443, 62078, 8009)


def ping(ip):
    try:
        if subprocess.run(["ping", "-c", "1", "-W", "1", ip], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0: return True
    except Exception: pass
    for p in PROBE_PORTS[:5]:
        try:
            with socket.create_connection((ip, p), timeout=0.3): return True
        except ConnectionRefusedError: return True
        except OSError: pass
    return False


def write(name, obj):
    os.makedirs(DIR, exist_ok=True)
    tmp = os.path.join(DIR, name + ".tmp")
    with open(tmp, "w") as f: json.dump(obj, f)
    os.chmod(tmp, 0o644); os.replace(tmp, os.path.join(DIR, name))


def sweep():
    net = ipaddress.ip_network(LAN, strict=False)
    ips = [str(h) for h in net.hosts()][:1024]
    with ThreadPoolExecutor(64) as ex: up = {ip for ip, ok in zip(ips, ex.map(ping, ips)) if ok}
    neigh = {}
    for ln in subprocess.run(["ip", "-4", "neigh", "show"], capture_output=True, text=True, timeout=5).stdout.splitlines():
        p = ln.split()
        if "lladdr" in p and p[-1] not in ("FAILED", "INCOMPLETE"):
            ip = p[0]
            if ipaddress.ip_address(ip) in net:
                neigh[ip] = [p[p.index("lladdr") + 1].lower(), ip in up or p[-1] in ("REACHABLE", "DELAY", "PROBE")]
    me = {}
    for ln in subprocess.run(["ip", "-4", "-o", "addr", "show", "scope", "global"], capture_output=True, text=True, timeout=5).stdout.splitlines():
        p = ln.split(); dev, ip = p[1], p[3].split("/")[0]
        if dev.startswith(("docker", "br-", "veth", "tailscale")) or ipaddress.ip_address(ip) not in net: continue
        try: mac = open(f"/sys/class/net/{dev}/address").read().strip().lower()
        except Exception: mac = ""
        neigh[ip] = [mac, True]; me[ip] = dev
    for ip in up:                                    # answered ping but no ARP entry (rare): keep it, without a MAC
        neigh.setdefault(ip, ["", True])
    gw = re.search(r"default via (\S+)", subprocess.run(["ip", "-4", "route", "show", "default"], capture_output=True, text=True, timeout=5).stdout)
    write("neigh.json", {"at": int(time.time()), "lan": LAN, "neigh": neigh, "self": me, "gateway": gw.group(1) if gw else ""})


def ssdp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2); s.settimeout(0.5)
    msg = b"M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\nST: upnp:rootdevice\r\n\r\n"
    loc = {}
    try: s.sendto(msg, ("239.255.255.250", 1900))
    except Exception: return
    end = time.time() + 3
    while time.time() < end:
        try: b, a = s.recvfrom(4096)
        except socket.timeout: continue
        except Exception: break
        m = re.search(rb"(?im)^location:\s*(\S+)", b)
        if m:
            u = m.group(1).decode("ascii", "replace")
            if re.match(r"^https?://%s[:/]" % re.escape(a[0]), u): loc[a[0]] = u      # only the device's own address
    s.close()
    write("ssdp.json", {"at": int(time.time()), "loc": loc})


def wake_requests():
    d = os.path.join(DIR, "wake")
    if not os.path.isdir(d): return
    net = ipaddress.ip_network(LAN, strict=False)
    for fn in sorted(os.listdir(d)):
        p = os.path.join(d, fn)
        try:
            mac = json.load(open(p)).get("mac", "")
            if re.fullmatch(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}", mac):
                pkt = b"\xff" * 6 + bytes.fromhex(mac.replace(":", "")) * 16
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                for dst in ((str(net.broadcast_address), 9), ("255.255.255.255", 9), (str(net.broadcast_address), 7)): s.sendto(pkt, dst)
                s.close()
                print("wake packet sent to", mac, flush=True)
        except Exception as e: print("wake failed:", e, flush=True)
        try: os.remove(p)
        except Exception: pass


if __name__ == "__main__":
    if not LAN:
        print("JARVIS_LAN is empty: network scanning is off. Sleeping.", flush=True)
        while True: time.sleep(3600)
    os.makedirs(os.path.join(DIR, "wake"), exist_ok=True)
    last_sweep = last_ssdp = 0
    while True:
        try:
            wake_requests()
            if time.time() - last_sweep > 60: sweep(); last_sweep = time.time()
            if time.time() - last_ssdp > 600: ssdp(); last_ssdp = time.time()
        except Exception as e: print("lanscan:", e, flush=True)
        time.sleep(2)
