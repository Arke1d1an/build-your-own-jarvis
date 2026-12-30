#!/usr/bin/env python3
"""Writes autoinstall.yaml, grub.cfg and README.txt for one edition.
usage: render.py personal|public [test] <stage-dir>   (stage-dir holds grub.orig.cfg from the Ubuntu ISO)"""
import os, re, sys, json

ed = sys.argv[1]
test = len(sys.argv) > 3 and sys.argv[2] == "test"
stage = sys.argv[-1]
here = os.path.dirname(os.path.abspath(__file__))
root = os.path.dirname(here)
brand = "Jarvis" if ed == "personal" else "your own AI (Jarvis project)"

def keys(path):
    p = os.path.join(root, path)
    return [l.strip() for l in open(p) if l.strip().startswith("ssh-")] if os.path.exists(p) else []

ai = {
    "version": 1,
    "refresh-installer": {"update": False},
    "locale": "en_US.UTF-8",
    "keyboard": {"layout": "us"},
    # The installer stops on these screens so the person picks the disk and makes their own account.
    "interactive-sections": [] if test else ["storage", "identity"],
    "storage": {"layout": {"name": "lvm", "sizing-policy": "all"}},
    "ssh": {"install-server": True, "allow-pw": ed == "public" and not test,
            "authorized-keys": keys("src/personal/owner-ssh.pub") if ed == "personal" else []},
    "packages": ["whiptail", "curl", "jq", "pciutils", "zstd", "python3", "git", "ca-certificates", "rsync"],
    "late-commands": [
        "cp -a /cdrom/jarvis /target/opt/jarvis-installer",
        "cp /target/opt/jarvis-installer/firstboot/jarvis-firstboot.service /target/etc/systemd/system/",
        "curtin in-target --target=/target -- systemctl enable jarvis-firstboot.service",
        # the wizard owns tty1 on first boot; the normal login prompt comes back afterwards
        "mkdir -p /target/etc/systemd/system/getty@tty1.service.d",
        "printf '[Unit]\\nAfter=jarvis-firstboot.service\\n' > /target/etc/systemd/system/getty@tty1.service.d/jarvis.conf",
    ],
    "shutdown": "reboot",
}
if ed == "personal":
    ai["identity"] = None  # filled in by the owner on the identity screen
if test:
    # VM test only: no password at all (locked), SSH key login for the tester
    ai["identity"] = {"hostname": "jarvis-test", "username": "tester", "realname": "Test", "password": "!"}
    ai["ssh"]["authorized-keys"] = keys("test/tester-ssh.pub")
    ai["ssh"]["allow-pw"] = False
    ai["storage"] = {"layout": {"name": "lvm", "sizing-policy": "all", "match": {"size": "largest"}}}
    # the tester has no password, so give it sudo without one (test VMs only) to read logs
    ai["late-commands"].append("printf 'tester ALL=(ALL) NOPASSWD:ALL\\n' > /target/etc/sudoers.d/90-jarvis-test")
ai ={k: v for k, v in ai.items() if v is not None}

# YAML is a superset of JSON: write JSON so no YAML library is needed
with open(os.path.join(stage, "autoinstall.yaml"), "w") as f:
    f.write("#cloud-config\n" + json.dumps({"autoinstall": ai}, indent=1) + "\n")

g = open(os.path.join(stage, "grub.orig.cfg")).read()
m = re.search(r'menuentry "[^"]*" \{.*?\n\}', g, re.S)
if not m:
    sys.exit("could not find the first boot entry in grub.cfg")
entry = m.group(0)
ours = re.sub(r'menuentry "[^"]*"', 'menuentry "Install %s - you pick the disk"' % brand, entry, 1)
ours = ours.replace("---", "autoinstall ---", 1)
if test:
    ours = ours.replace("autoinstall ---", "autoinstall console=tty0 ---", 1)
g = g[:m.start()] + ours + "\n" + g[m.start():]
g = re.sub(r"set timeout=\d+", "set timeout=%d" % (3 if test else 15), g, 1)
open(os.path.join(stage, "grub.cfg"), "w").write(g)

open(os.path.join(stage, "README.txt"), "w").write(f"""{'JARVIS - PERSONAL INSTALLER (private: do not share this USB stick)' if ed == 'personal' else 'JARVIS PROJECT - INSTALL YOUR OWN AI'}

Boot from this USB stick and choose "Install {brand}".
1. Pick the disk to install on (everything on that disk is erased).
2. Make your account (your name, a computer name, a password you choose).
3. The computer restarts, then a setup screen appears on the screen of that computer.
   It finds your graphics card(s), installs the right drivers, and {'restores Jarvis' if ed == 'personal' else 'asks what to call your AI'}.
4. At the end it shows an address like https://192.168.1.50 . Open it in a browser:
   the start page there has Download buttons for the Windows, Mac and Linux apps.

Keeping Windows instead? Open the "windows" folder on this stick and double-click
"Install on Windows.cmd" (needs Windows 10/11, it uses WSL2 + Docker).

No passwords, API keys or tokens are on this stick. You type them yourself during setup.
""")
print("rendered", ed, "test" if test else "")
