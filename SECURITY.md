# Security

## What protects what

| What | How |
|---|---|
| Your Anthropic API key, the Hands machine keys, the journal (memory) | **AES-256-GCM** with a separate key per purpose, derived with **HKDF-SHA-384** from a 256-bit master key (`/data/keys/master.key`, mode 600, in the `core-data` volume). Tampering is detected (GCM tag, bound to the purpose). See `core/app/vault.py`. |
| Connections on your network | HTTPS by Caddy with its own certificate authority: **ECDSA P-384** keys, **TLS 1.3 only**, HSTS. |
| Connections from anywhere | Tailscale (WireGuard) plus HTTPS with a real Let's Encrypt certificate for your `*.ts.net` name. No ports are opened on your router. |
| Commands to your computers (Hands) | Each computer has its own 256-bit key. Every job and result is signed with **HMAC-SHA-384** and time-limited, and downloads are checked with **SHA-384**. A new computer does nothing until the owner approves it in the HUD. Agents run as the signed-in user, never as admin. |
| Who can use the assistant | Open WebUI accounts. The first account is the owner (admin). Settings, the API key, approvals and installers are admin-only and checked on the server. |
| Your guardian (network watch) | Reads only: the proxy's access log, the local network's neighbour table and, if you connect one, your router's firewall log over SSH with the assistant's own key. **Watch-only by default.** Blocking needs a pfSense router **and** the owner switching auto-block on; it then blocks only public internet addresses, for 24 hours, at most 40 a day, never your own networks, and reports each block. |
| Power buttons on the map | Owner only (Open WebUI admin, checked on the server), always confirmed in the browser, and only for machines the assistant can already reach (Proxmox API/SSH, its SSH key, Hands, or Wake-on-LAN). |
| Ears (voice and face ID) | Runs on your server; audio and camera frames are processed in memory and not kept. Voice and face profiles are numbers (embeddings), stored encrypted with AES-256-GCM. The face models are downloaded once and checked against a SHA-256 checksum. |
| Your home's location | Your city is guessed from your public IP (ipwho.is). If you type your address, it goes once to OpenStreetMap (Nominatim and Overpass) to fetch the building's outline, and **is not stored**: only the outline (in metres, without coordinates), the number of floors and a label you choose. |
| Claude plan sign-in | `./jarvisctl login` runs Claude Code's own sign-in inside the core container. The sign-in is kept in the `core-data` volume; the assistant never sees your password. |
| Internal tokens | Random 256-bit tokens in `stack/.env` (mode 600). They are not the API key. |

The API key never travels through a chat. It goes from the setup panel to your own server, is checked with
Anthropic, and is stored encrypted. Chats are stored by Open WebUI in its own database (the `openwebui-data`
volume), which is not encrypted by this project. Use disk encryption on the host if you need that.

## About "military-grade"

The algorithms above are the ones in the NSA's **CNSA suite** (AES-256, SHA-384, ECDSA/ECDH P-384), which is what
US national security systems use. To be precise about what that does and does not mean:

- This project uses the same **algorithms**. It is **not** a FIPS 140-3 validated module and is not certified for
  government use. The cryptography comes from Python's `cryptography` package (OpenSSL), Go's standard library (Caddy)
  and WireGuard.
- TLS 1.3 lets the two ends pick the cipher. Most browsers pick AES-128-GCM or ChaCha20-Poly1305, which are both still
  strong. Go (Caddy) doesn't let a server force AES-256 in TLS 1.3.
- WireGuard (Tailscale) uses ChaCha20-Poly1305 and Curve25519. They are modern and well-reviewed, but not CNSA.
- Anything you send to Claude goes to Anthropic over HTTPS and is handled under Anthropic's terms.

## Keep it safe

- `./jarvisctl backup` copies the master key with the data. Keep backups somewhere safe: anyone with the backup
  can read the memory.
- Use the Tailscale address. Don't forward ports on your router to the assistant.
- Give Hands only to computers you own, and remove ones you no longer use.
- Leave auto-block off until you have watched your guardian's reports for a while.
- Update regularly: `./jarvisctl update`.

## Reporting a problem

Please open a private security advisory on this repository (Security > Report a vulnerability) rather than a public issue.
