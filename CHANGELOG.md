# Changelog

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
