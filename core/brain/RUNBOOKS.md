# Runbooks (general homelab playbooks)

These are starting points. Adapt them to the owner's machines, and keep what you learn in your journal.

## First contact with a machine
1. Ask the owner what it is and how to reach it (address, user). They add your public key to it.
2. `ssh -i /data/ssh/id_ed25519 -o StrictHostKeyChecking=accept-new user@host 'hostname; uname -a; uptime'`
3. Save it to the journal: name, address, user, role, anything special ("shared with family", "don't reboot after 6pm").

## Proxmox VE host
- Read-only overview: `pveversion`, `qm list`, `pct list`, `pvesm status`, `zpool status`, `ip -br a`.
- A VM's config: `qm config <vmid>`; console log: `qm terminal` is interactive - avoid; use the guest agent
  (`qm guest exec <vmid> -- cmd`) when it is installed.
- Never stop/restart a VM or the host without asking. Snapshots before risky changes: `qm snapshot <vmid> <name>`.
- Network changes (`/etc/network/interfaces`) can cut you off: back up, show the owner the diff, ask.

## NAS (TrueNAS / ZFS)
- Health: `zpool status -x`, `zpool list`, `zfs list -o name,used,avail`, SMART: `smartctl -H /dev/sdX`.
- On TrueNAS prefer the middleware (`midclt call pool.query`) over raw ZFS so the UI stays in sync.
- Scrubs, snapshots and replication: report state; change schedules only when asked.

## Router / firewall (pfSense, OPNsense, others)
- Audit first: rules, NAT, DHCP leases, DNS. Propose changes with the exact rule and the risk; apply only after a yes.
- Keep a backup of the config before any change.

## Windows machines
- With Hands connected: screenshot first, then act. Without: ask the owner to enable OpenSSH Server, then use
  PowerShell over SSH (`powershell -NoProfile -Command ...`).
- Shared machines (several people sign in): never touch other users' sessions or files.

## Linux servers
- `systemctl --failed`, `journalctl -p err -b`, `df -h`, `free -h`, `docker ps` give a quick health picture.
- Package upgrades and reboots: ask first.
