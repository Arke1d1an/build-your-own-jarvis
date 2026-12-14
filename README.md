# Build Your Own Jarvis

Your own AI assistant, running on your own computer or server, with **the name you give it**.

- **A brain:** Claude (Anthropic), through Claude Code, with helper agents for research, your network, storage and Windows machines.
- **A chat window:** [Open WebUI](https://github.com/open-webui/open-webui), in the browser, as a desktop app, and as Android and iPhone apps.
- **A voice:** [Kokoro](https://github.com/remsky/Kokoro-FastAPI) text-to-speech, running locally. Six voices to choose from.
- **A HUD:** an animated head in the corner that shows what it's doing and which agents are working.
- **A memory:** an encrypted journal shared by every device you use. It remembers across chats and devices.
- **Hands (optional, you approve each one):** it can see and control your Windows PCs and Macs, as you, never as admin.
- **Homelab tools:** it finds the machines on your network, and reads your Proxmox VE host if you give it access.
- **Private access from anywhere** with [Tailscale](https://tailscale.com), using a real HTTPS certificate.
- **Encrypted:** AES-256-GCM at rest, HTTPS everywhere. See [SECURITY.md](SECURITY.md).

> You need an **Anthropic API key** ([console.anthropic.com](https://console.anthropic.com/settings/keys)).
> Usage is billed to your Anthropic account. Everything else here is free and runs on your hardware.

---

## Install

The installer checks your hardware first and then asks where the assistant should live:

| Option | Good for |
|---|---|
| **1. This computer** | trying it out, or a computer that is always on (Windows, Mac or Linux) |
| **2. A Linux server on your network** | an always-on assistant. The installer looks for SSH servers for you |
| **3. A new VM on your Proxmox host** *(beta)* | homelabs: it creates an Ubuntu VM and installs everything into it |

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
3. A **setup panel** appears. Paste your Anthropic API key there, and pick the brain (Sonnet, Opus or Haiku) and the
   voice. The key is checked with Anthropic, stored encrypted, and **never goes into a chat**.
4. The panel connects everything by itself: the brain, the default model and spoken replies. Say hello.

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
Windows or Mac and run it on that computer. The download is checked against a SHA-384 checksum before it runs. The
computer then shows up as **waiting for your OK**: click **Approve**. Only the owner can approve. Each computer gets
its own key, every command is signed (HMAC-SHA-384), and you can pause or remove it any time.

## Control it

```sh
./jarvisctl status        # what's running         ./jarvisctl logs core     # recent logs
./jarvisctl update        # newest version         ./jarvisctl restart | stop | start
./jarvisctl tailscale     # sign in to Tailscale   ./jarvisctl url           # its address
./jarvisctl backup        # copy all its data      ./jarvisctl ca            # its certificate and fingerprint
./jarvisctl uninstall     # remove (keeps data)    ./jarvisctl uninstall --purge   # remove everything
```

On Windows use `jarvisctl.cmd`.

## How it fits together

```
 phone / laptop / browser ──HTTPS──► proxy (Caddy) ─┬─► openwebui   chat window, accounts
        │                               ▲            ├─► core        Claude Code brain + bridge + journal + Hands hub
        └──Tailscale (*.ts.net)─────────┘            └─► (core) ◄── your PCs/Macs (Hands agents, signed)
                                                      tts (Kokoro voice) · ollama (optional, local models)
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
Caddy, Tailscale and Ollama, each under its own license. "Jarvis" is just the default name: call yours whatever you like.

MIT licensed. See [LICENSE](LICENSE).
