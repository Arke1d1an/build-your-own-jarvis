# Build Your Own Jarvis

Your own AI assistant, running on your own computer or server, with **the name you give it**.

### New in 2.0

- **A living network map.** A holographic 3D map of everything on your network: computers, VMs, router, phones, TVs,
  speakers. Live temperatures and load, parts lists, firmware and pending updates, and power buttons (restart, shut
  down, Wake-on-LAN) that only you can press. Click the assistant's name in the HUD, or press **Ctrl+Alt+N**.
- **Your home, on the map.** Setup guesses your city from your internet connection. Pick a house, an apartment
  building or an office, with your floor lit up. Or type your address once to draw your real building from
  OpenStreetMap. **Only the shape is kept: your address is never saved.**
- **A guardian ninja, with his own name.** Every install makes up a new name for him (or you choose one). He watches
  who knocks at your assistant's door, new devices joining your network, your router's firewall log, and the daily list
  of flaws attackers are using right now. He **watches and reports** by default. With a pfSense router connected, you
  can let him block attackers for 24 hours.
- **A fast lane.** A small local model (Ollama) answers quick questions and small talk instantly and for free. Claude
  gets everything else, and is told what the fast lane said so it can correct it.
- **Gets better every night.** At 4 AM it reviews the day's chats and writes itself lessons. Bigger changes become
  proposals that wait for your OK.
- **Ears (optional):** say its name to talk to it ("Friday, ..."), and teach it your voice and face so it knows when
  it's really you. Speech, voice ID and face ID all run on your own server.
- **Hands for Linux** joins Windows and Mac, and you can **use your Claude plan** (Pro/Max) instead of an API key.

### Everything it does

- **A brain:** Claude (Anthropic), through Claude Code, with helper agents for research, your network, storage and Windows machines.
- **A chat window:** [Open WebUI](https://github.com/open-webui/open-webui), in the browser, as a desktop app, and as Android and iPhone apps.
- **A voice:** [Kokoro](https://github.com/remsky/Kokoro-FastAPI) text-to-speech, running locally. Six voices to choose from.
- **A HUD:** an animated head in the corner that shows what it's doing and which agents are working.
- **A memory:** an encrypted journal shared by every device you use. It remembers across chats and devices.
- **Hands (optional, you approve each one):** it can see and control your Windows PCs, Macs and Linux computers, as you, never as admin.
- **Homelab tools:** it finds the machines on your network, and reads your Proxmox VE host and pfSense/OPNsense router if you give it access.
- **Private access from anywhere** with [Tailscale](https://tailscale.com), using a real HTTPS certificate.
- **Encrypted:** AES-256-GCM at rest, HTTPS everywhere. See [SECURITY.md](SECURITY.md).

> You need an **Anthropic API key** ([console.anthropic.com](https://console.anthropic.com/settings/keys)), billed
> to your Anthropic account, **or a Claude Pro/Max plan** (run `./jarvisctl login` once). Everything else here is free
> and runs on your hardware.

---

## Install

The installer checks your hardware first and then asks where the assistant should live:

| Option | Good for |
|---|---|
| **1. This computer** | trying it out, or a computer that is always on (Windows, Mac or Linux) |
| **2. A Linux server on your network** | an always-on assistant. The installer looks for SSH servers for you |
| **3. A new VM on your Proxmox host** *(beta)* | homelabs: it creates an Ubuntu VM and installs everything into it |

### From a USB stick (new in 3.0)

No computer to spare an install on? Build the **installer ISO** in [`iso/`](iso/README.md), write it to a USB stick and
boot from it. You pick the disk, make your account, and on first start a short wizard asks for your AI's name, its
voice (two original voices: *Aoife*, warm female, and *Rowan*, calm male), your trading room and its agents, and any
paid helpers you want next to the local AI (Claude, Grok, Perplexity, OpenAI, Gemini: your own keys, all optional).
It finds your graphics cards (NVIDIA, AMD, Intel Arc, or a mix of them), installs the right drivers, and on a GeForce
RTX 20/30/40 switches on the faster AI-rate unlock by itself (undo: `sudo jarvis-gpu-unlock remove`). When it is done
the screen shows an address; its `/get/` page has Download buttons for the Windows, Mac and Linux apps.
Keeping Windows? The stick's `windows` folder installs the same thing inside WSL2.
Tip: at the disk step tick **"Encrypt the LVM group with LUKS"** so the whole disk is encrypted (see
[SECURITY.md](SECURITY.md#make-it-as-strong-as-it-can-be-5-minutes)). Running it with no screen? The phone and desktop
apps have **Find on my network**, and the Android app has **Nearest help**: the closest shelter or hospital by GPS,
even with no internet.

### Linux or Mac

```sh
curl -fsSL https://raw.githubusercontent.com/Arke1d1an/build-your-own-jarvis/main/install.sh | sh
```

### Windows (PowerShell)

```powershell
irm https://raw.githubusercontent.com/Arke1d1an/build-your-own-jarvis/main/install.ps1 | iex
```

Or download the code (green **Code** button > Download ZIP) and run `sh install.sh` (Linux/Mac) or
`powershell -ExecutionPolicy Bypass -File install.ps1` (Windows).

### Command line only (no questions)

```sh
sh install.sh --yes --name Friday --owner "Alex" --voice bf_emma
sh install.sh --yes --name Friday --target ssh://alex@192.168.1.50          # install on that server
sh install.sh --yes --name Friday --target proxmox://root@192.168.1.10      # new VM on Proxmox (beta)
sh install.sh --yes --name Friday --ollama --ears                           # with the fast lane and Ears
sh install.sh --yes --name Friday --router admin@192.168.1.1 --ninja-name Kazemaru   # read your router; name your ninja
```

All options: `python3 installer/jarvis_setup.py --help`.

**What it needs:** 8 GB RAM (4 GB minimum), 15 GB free disk, 64-bit Intel/AMD or ARM (Apple Silicon, Raspberry Pi 5),
and Docker. The installer offers to install Docker on Linux. On Windows and Mac it walks you through Docker Desktop.
A GPU is optional: with an NVIDIA card the voice runs on the GPU.

### After installing

1. Open the address the installer prints, for example `https://friday.your-tailnet.ts.net` or `https://192.168.1.50`.
   On a home-network address your browser warns about the certificate the first time. It is your assistant's
   own certificate, so continue (or use the Tailscale address, which has a real certificate).
2. **Create the first account.** It becomes the owner (admin).
3. A **setup panel** appears. Paste your Anthropic API key there (or choose **My Claude plan** and run
   `./jarvisctl login` on the server), and pick the brain (Sonnet, Opus or Haiku) and the voice. A key is checked
   with Anthropic, stored encrypted, and **never goes into a chat**.
4. The panel connects everything by itself: the brain, the default model and spoken replies. Say hello.
5. Press **SET YOUR HOME** in the panel (or open the map and click your home) to pick a house, apartment or office.

## The network map and your guardian

Click the assistant's name at the top of the HUD (or press **Ctrl+Alt+N**). Drag to turn, scroll to zoom, click
anything for its details. The **☰** menu lists everything.

- **On Linux** the installer adds a small helper (`lanscan`) on the host's own network. It sees each device's maker
  (MAC address), finds smart TVs and speakers, knows your router, and can wake computers. On Windows and Mac (Docker
  Desktop) the map works by address only.
- **Proxmox:** give the assistant's SSH key (shown in the setup panel) to `root` on your Proxmox host and install with
  `--pve root@<host>`. You get the host's and every VM's temperatures, parts, updates and power buttons.
- **Router:** install with `--router admin@<router>` (pfSense or OPNsense, with the assistant's SSH key) for its
  temperatures, traffic and firewall log.
- **Your guardian** walks the line between your home and the router. Click him for his scroll: reports (each one
  replayable), the gate, blocks, a threat scroll and every move he knows. **ALLOW AUTO-BLOCK** lets him block attackers
  at a pfSense router for 24 hours (public internet addresses only, at most 40 a day, each one reported). Rename him
  there, or in the setup panel.

You can change these settings any time at `https://<address>/#assistant-setup`.

## Tailscale (recommended)

With Tailscale your phone and laptop reach the assistant from anywhere, privately, without opening ports on your router.

- The installer starts a Tailscale container and prints a sign-in link. Sign in with **your** Tailscale account
  (free for personal use). You can also do it later with `./jarvisctl tailscale`.
- Once, in the Tailscale admin console under **DNS**, turn on **MagicDNS** and **HTTPS Certificates**.
- Install Tailscale on your phone and laptop with the same account. Your assistant is then at
  `https://<name>.<your-tailnet>.ts.net`.

## Apps

| App | Where |
|---|---|
| **Android** | `Jarvis-<version>.apk` on the [Releases](../../releases) page (allow "install unknown apps" once), or build `apps/android` |
| **iPhone / iPad** | build `apps/ios` with Xcode on a Mac (see [apps/ios](apps/ios/README.md)) |
| **Desktop** (Windows, Mac, Linux) | `apps/desktop`: `npm install && npm start`, or `npm run dist:win` / `dist:mac` / `dist:linux` |

Every app asks for your assistant's address the first time. The Tailscale address works everywhere.

## Add your computers ("Hands")

Click the assistant's head, then **Systems connected**, then **Add a computer**. Copy the one-line command for
Windows, Mac or Linux and run it on that computer. The download is checked against a SHA-384 checksum before it runs. The
computer then shows up as **waiting for your OK**: click **Approve**. Only the owner can approve. Each computer gets
its own key, every command is signed (HMAC-SHA-384), and you can pause or remove it any time.

## Control it

```sh
./jarvisctl status        # what's running         ./jarvisctl logs core     # recent logs
./jarvisctl update        # newest version         ./jarvisctl restart | stop | start
./jarvisctl tailscale     # sign in to Tailscale   ./jarvisctl url           # its address
./jarvisctl backup        # copy all its data      ./jarvisctl ca            # its certificate and fingerprint
./jarvisctl login         # use your Claude plan (Pro/Max) instead of an API key
./jarvisctl uninstall     # remove (keeps data)    ./jarvisctl uninstall --purge   # remove everything
```

On Windows use `jarvisctl.cmd`.

## How it fits together

```
 phone / laptop / browser ──HTTPS──► proxy (Caddy) ─┬─► openwebui   chat window, accounts
        │                               ▲            ├─► core        Claude Code brain + bridge + journal + Hands hub
        └──Tailscale (*.ts.net)─────────┘            └─► (core) ◄── your PCs/Macs (Hands agents, signed)
                                                      tts (Kokoro voice) · ollama (optional, fast lane)
                                                      ears (optional) · lanscan (Linux, host network)
```

Everything runs as one Docker Compose stack in `stack/`. The settings the installer chose are in `stack/.env`.
The assistant's own files (encrypted memory, keys, its handbook `CLAUDE.md`, its agents) live in the
`core-data` volume.

## Make it yours

- **Name, voice, brain:** the setup panel (`#assistant-setup`).
- **Personality and handbook:** `core/brain/PERSONA.md`, `core/brain/CLAUDE.md` and `core/brain/RUNBOOKS.md`. Placeholders
  like `{{NAME}}` and `{{OWNER}}` are filled in when it starts. It also keeps its own notes below `## Notes` in its handbook.
- **Helper agents:** `core/brain/agents/*.md`.

## Credits

Made by [Arke1d1an](https://github.com/Arke1d1an). Built on Claude Code (Anthropic), Open WebUI, Kokoro-FastAPI,
Caddy, Tailscale, Ollama, faster-whisper, SpeechBrain, OpenCV Zoo face models and OpenStreetMap data
(© OpenStreetMap contributors, ODbL), each under its own license. "Jarvis" is just the default name: call yours whatever you like.

MIT licensed. See [LICENSE](LICENSE).
