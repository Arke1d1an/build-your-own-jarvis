"""Lets the apps find this assistant on the home network (handy for a server with no screen).

The phone or desktop app sends "BYOJ-DISCOVER 1" by UDP broadcast to port 47474; this answers with the assistant's
name, its https address as seen from the asker's network, the version and the SHA-256 fingerprint of the
assistant's own certificate authority (the same one `jarvisctl ca` prints).

Nothing secret is in the answer, and it answers only private (home / Tailscale) addresses. An answer is just a hint:
the apps still connect over HTTPS and accept only a certificate they trust, so a fake answer cannot read anything.
Turn it off with DISCOVERY=0 in stack/.env.
"""
import base64, hashlib, ipaddress, json, os, socket, time

PORT = int(os.environ.get("DISCOVERY_PORT", "47474"))
NAME = os.environ.get("JARVIS_NAME", "Assistant")[:40]
VERSION = os.environ.get("JARVIS_VERSION", "3.0.0")
HTTPS_PORT = int(os.environ.get("HTTPS_PORT", "443") or 443)
PUBLIC = os.environ.get("JARVIS_PUBLIC_URL", "")
CA = os.environ.get("CA_FILE", "/caddy-data/public/root.crt")


def ca_fingerprint():
    try:
        pem = open(CA).read()
        der = base64.b64decode("".join(l for l in pem.splitlines() if l and not l.startswith("-----")))
        h = hashlib.sha256(der).hexdigest().upper()
        return ":".join(h[i:i + 2] for i in range(0, len(h), 2))
    except Exception:
        return ""


def my_ip_towards(addr):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((addr, 9)); return s.getsockname()[0]
    finally:
        s.close()


def private(a):
    ip = ipaddress.ip_address(a)
    return ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10")    # home networks, Tailscale


def main():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind(("0.0.0.0", PORT))
    print("discovery: answering on udp/%d" % PORT, flush=True)
    seen = {}
    while True:
        data, (addr, port) = s.recvfrom(512)
        if not data.startswith(b"BYOJ-DISCOVER") or not private(addr):
            continue
        now = time.time()
        if now - seen.get(addr, 0) < 0.3:          # a few answers a second per asker is plenty
            continue
        seen[addr] = now
        if len(seen) > 1000:
            seen.clear()
        try:
            ip = my_ip_towards(addr)
            url = "https://%s%s" % (ip, "" if HTTPS_PORT == 443 else ":%d" % HTTPS_PORT)
            ans = {"byoj": 1, "name": NAME, "url": url, "version": VERSION, "ca": ca_fingerprint()}
            if ".ts.net" in PUBLIC:
                ans["tailscale"] = PUBLIC
            s.sendto(json.dumps(ans).encode(), (addr, port))
        except Exception as e:
            print("discovery: %s" % e, flush=True)


if __name__ == "__main__":
    main()
