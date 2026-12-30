# Jarvis installer ISOs

A bootable USB installer built from the official **Ubuntu 26.04.1 Server** image:

| Edition | What it is | Share it? |
|---|---|---|
| **public** | A blank AI from the Jarvis project ("Build Your Own Jarvis") with a first-boot wizard. No personal data. | Yes. |

The image carries no a password, API key, token, `secrets.env` or HDHomeRun DeviceAuth. Keys are typed on first boot.

## Build (any Linux computer with Docker; no sudo)

Clone this repository, then `cd iso && ln -s .. repo` (the build packs the project it sits in).
For VM tests put your SSH public key in `test/tester-ssh.pub`.

```bash
cd iso
./build.sh public            # out/jarvis-public-3.0.0.iso
./build.sh public --test     # VM test build: picks the disk itself, answers from test/answers-public.env
bash test/test-gpu.sh        # GPU detection against saved lspci listings
```

Every build runs safety scans before writing the ISO and stops if one fails:
`tools/secret-scan.sh`, `tools/restricted-scan.sh` and `tools/personal-scan.sh`. The personal-scan word list is yours and
private: `~/.config/jarvis-iso/personal-terms.txt` (your name, street, local network...), never in the project.

Write the ISO to a USB stick with balenaEtcher, Rufus (DD mode) or `dd`.

## What the computer needs

64-bit PC, **8 GB RAM** (16 GB+ for bigger local models), **64 GB disk minimum** (128 GB+ recommended: the containers
take about 30 GB, models 5-20 GB more), internet during the first start. A graphics card is optional.

## What happens on a computer

1. **Boot the USB stick** and pick *Install … - you pick the disk*. Ubuntu's installer shows the disks; you choose
   one and make your account. Nothing else is asked. The disk you pick is erased.
   Recommended: tick **"Encrypt the LVM group with LUKS"** there and choose a long passphrase, so the whole disk is
   encrypted (you type the passphrase at each start; keep it safe, it cannot be recovered).
2. **First start**: a short wizard on the screen, then it installs by itself (15-60 min):
   - **GPU**: finds NVIDIA, AMD and Intel cards and installs drivers from Ubuntu
     (NVIDIA open driver + container toolkit, AMD ROCm, Intel compute runtime, Vulkan for all).
     Mixed boxes (AMD+NVIDIA, Intel Arc+AMD, Intel Arc+NVIDIA) use **Vulkan** in Ollama/llama.cpp, which drives every
     vendor's card together. `jarvis-gpu mode cuda|rocm|vulkan|cpu` switches later.
     An Intel or Ryzen processor's own graphics is listed but not used for models.
   - **RTX unlock** (on automatically for GeForce RTX 20/30/40; undo: `sudo jarvis-gpu-unlock remove`): the community tensor-rate unlock
     (github.com/Zagitta/gpu-unlock, GPL-2.0, pinned commit). RTX 20/30/40 only, makes the card hotter.
     With Secure Boot you type a one-time password and confirm it on the blue MOK screen after the restart.
   - **The AI**: installed with the wizard's choices (see below).
3. **The screen shows the address**, e.g. `https://192.168.1.50/`, and above every login prompt afterwards.
   `https://<address>/get/` has **Download** buttons for the desktop app (Windows, macOS Apple/Intel, Linux)
   and the Android app, and the certificate to trust.

### Public wizard

- the AI's **name** and the owner's first name
- **voice**: *Aoife* (female, a warm British-Isles voice) or *Rowan* (male), or a US voice. Both are original blends of
  Kokoro's stock voices; they do not copy any real person or actor. Kokoro has no true Irish voice, so Aoife is a soft
  lilt, not a real Irish accent.
- the **trading room** and its four agents (Scout, Analyst, Risk, Trader; paper trading only). Give a movie and the
  names are made up in that film's spirit, never its characters' names.
- **World Watch** home town (optional, rough position only)
- **paid helpers** (optional): Claude (Pro/Max sign-in, or an API key), Grok (xAI), Perplexity, OpenAI, Gemini.
  Keys are typed into a hidden box and stored root-only; change them with `sudo jarvis-ai keys`.
- Tailscale for the phone (optional)

### Keep Windows?

The `windows` folder on the stick: double-click **Install on Windows.cmd**. It turns on WSL2, imports Ubuntu 26.04.1
as `JarvisAI` and runs the same first-start setup inside it (NVIDIA through the Windows driver; other cards through
Vulkan on Direct3D 12).


## Limits (honest)

- Tested in a Proxmox VM (no GPU): install, disk picker, first start, web page and download page.
- Apps 3.0.0: the phone app's **Nearest help** (GPS + compass + saved shelter/hospital list, works offline) and
  **Find on my network** (udp/47474) in the phone and desktop apps. The server answers only home/Tailscale addresses.
  The NVIDIA/AMD/Intel driver paths are tested only against saved hardware listings, not on real cards.
- The Windows path is untested (it would install WSL on a shared machine).
- ZLUDA is not bundled: Vulkan already covers mixed vendors, and ZLUDA's licence/status changes.
- macOS apps are not signed by Apple: run *Open me first* once.

## Layout

```
build.sh              the build          builder/   Docker image with xorriso
tools/render.py       autoinstall + boot menu        tools/*-scan.sh  safety scans
src/common/           first start, GPU, Docker, download page (both editions)
src/public/           wizard, install, World Watch (civil layers only), trading room
src/windows/          the Windows (WSL2) path
test/                 answers for VM tests, GPU fixtures
```
