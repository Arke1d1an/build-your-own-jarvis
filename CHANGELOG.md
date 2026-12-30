# Changelog

## 3.0.0 - 2026-12-30

**Install from a USB stick.** A bootable installer ISO (`iso/`), built from the official Ubuntu 26.04.1 Server image.
- You pick the disk in Ubuntu's own installer; everything else is a short first-start wizard: the AI's name, its
  voice, the trading room and its agents, World Watch's home town, and optional paid helpers.
- **Two original voices**: Aoife (warm, gentle, British-Isles lilt) and Rowan (calm, low). Both are blends of Kokoro's
  stock voices, not copies of any real person.
- **Paid helpers next to the local AI**: Claude (your Pro/Max plan or an API key), Grok, Perplexity, OpenAI and
  Gemini appear as extra models in the chat. Keys are typed once into a hidden box and stored root-only.
- **Graphics cards**: NVIDIA (open driver + container toolkit), AMD (ROCm), Intel Arc (compute runtime), and mixed
  boxes (AMD+NVIDIA, Arc+AMD, Arc+NVIDIA) through Vulkan, which runs every vendor's card together.
  `jarvis-gpu mode cuda|rocm|vulkan|cpu` switches later. The RTX 20/30/40 tensor-rate unlock is switched
  on automatically when such a card is found (hotter card; undo: `sudo jarvis-gpu-unlock remove`).
- **World Watch**: the live globe (flights, ships, satellites, quakes, weather, news, antenna TV from an HDHomeRun)
  and an emergency card with nearby shelters, hospitals and water.
- **Trading room**: four agents on paper trading only (no real money, no exchange keys). Name them yourself, or give a
  movie and get made-up names in its spirit.
- **Download page** at `https://<address>/get/` with the desktop app for Windows, macOS (Apple and Intel) and Linux,
  and the Android app.
- **Windows path**: the stick's `windows` folder sets up WSL2 and runs the same installer there.
- Every ISO build runs secret and personal-data scans and stops if anything is found.

**Phone and desktop apps 3.0.0**
- **Nearest help, even offline** (Android): the phone's own GPS and compass point you to the nearest shelter,
  hospital, fire station or police station, with distance and an arrow. The list is saved on the phone while online
  (from your assistant, or straight from OpenStreetMap) and keeps working with no internet or signal. Open it from the
  "can't reach" screen or by long-pressing the app icon. Only a rounded (~10 km) position is ever sent, to your own
  assistant first.
- **Find on my network**: the Android and desktop apps can find a server with no screen. The server answers a local
  broadcast (udp/47474, `stack/docker-compose.discovery.yml`, on by default on Linux; `DISCOVERY=0` turns it off)
  with its name, address and certificate fingerprint. The apps still check the certificate before sending anything.
- The Android app update installs over 2.0.0 (same signing key).

**Also**
- The installer loads `stack/docker-compose.local*.yml` add-ons last, so local changes survive updates.
- SECURITY.md: a plain-words section on what the encryption protects, and a 5-minute checklist (full-disk encryption
  with LUKS at the installer's disk step, certificate check, Tailscale, phone lock, updates).

## 2.0.0 - 2026-12-17

The big one: your assistant now sees your whole network, guards it, and gets better on its own.

**Highlights**
- **Network map.** A holographic 3D map of every device on your network (click the assistant's name in the HUD, or
  press Ctrl+Alt+N). Live temperatures, load, parts lists, firmware and pending updates for your server, a Proxmox
  host and its VMs, a pfSense/OPNsense router and every computer with Hands. Device makers are recognised by MAC
  address; smart TVs and speakers are found automatically. Restart, shut down and Wake-on-LAN buttons, owner only,
  always with a confirmation.
- **Your home on the map.** Setup guesses your city from your internet address. Pick a house, apartment building,
  office or cabin, with your floor lit up. Or type your address once to draw your real building's outline from
  OpenStreetMap: only the shape is kept, the address is never stored.
- **A guardian ninja with his own name.** Every install makes one up (or set your own with `--ninja-name`, or in the
  setup panel). He watches the assistant's front door, new devices on your network, your router's firewall log, and
  the CISA list of flaws attackers are using right now. He watches and reports by default; with a pfSense router you
  can let him block attackers for 24 hours (public addresses only, daily limit, every block reported).

**Also new**
- **Fast lane:** with `--ollama`, a small local model (llama3.2:3b) answers quick questions and small talk instantly.
  Claude gets the rest, plus a note of what the fast lane said.
- **Nightly self-review:** at 4 AM the assistant reads the day's chats and writes itself lessons. Bigger changes are
  proposals that wait for your OK. Turn it off or change the hour in the setup panel.
- **Ears** (`--ears`, optional): wake word ("Friday, ..."), voice ID and face ID, all on your own server
  (faster-whisper, SpeechBrain, OpenCV Zoo). Profiles are stored encrypted. GPU used when there is one.
- **Hands for Linux:** a one-line installer (systemd user service), next to Windows and Mac.
- **Use your Claude plan:** pick "My Claude plan (Pro/Max)" in the setup panel and run `./jarvisctl login` once,
  instead of an API key.
- Installer options: `--router`, `--ninja-name`, `--autoblock`, `--ears`. On Linux a small host-network helper
  (`lanscan`) gives the map MAC addresses and Wake-on-LAN.
- The HUD shows a status line from Ears and opens the map from its title.

**Upgrading from 1.0:** `./jarvisctl update`. Your data, key and settings stay. Run the installer again if you want
the new options (fast lane, Ears, router).

## 1.0.0 - 2026-12-14
First public release.

- One Docker Compose stack: core (Claude Code brain, bridge, encrypted journal, Hands hub), Open WebUI, Kokoro voice,
  Caddy HTTPS proxy, optional Tailscale and Ollama.
- An installer for Linux, macOS and Windows: hardware detection, a network search for servers, and deployment on this
  computer, on a Linux server over SSH, or in a new Proxmox VM (beta). There's also a no-questions command-line mode
  and `jarvisctl`.
- A first-run setup panel: name, API key (validated and stored encrypted), brain and voice. Open WebUI is connected
  automatically.
- HUD with Systems connected and one-line, checksum-verified installers for Windows and Mac Hands agents.
- Android, iPhone and desktop apps that ask for your assistant's address on first run.
