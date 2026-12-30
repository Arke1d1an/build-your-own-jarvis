#!/bin/bash
# First boot: questions first (so you can walk away), then GPU drivers, Docker, the edition's install, the download page.
# Re-run by hand any time with:  sudo bash /opt/jarvis-installer/firstboot/firstboot.sh
set -uo pipefail
. /opt/jarvis-installer/lib.sh
mkdir -p /var/lib/jarvis
[ "$EDITION" = personal ] && TITLE="Jarvis - restoring your setup" || TITLE="Your own AI - first start"
chvt 1 2>/dev/null || true
# keep boot messages from scribbling over the wizard: kernel to errors only, systemd status lines off
dmesg -n 1 2>/dev/null || true; kill -s RTMIN+21 1 2>/dev/null || true
clear
cat <<'EOF'

       _                  _
      | | __ _ _ ____   _(_)___
   _  | |/ _` | '__\ \ / / / __|
  | |_| | (_| | |   \ V /| \__ \
   \___/ \__,_|_|    \_/ |_|___/     first start

EOF
say "Setup log: $LOG"

# ---- network (everything below downloads drivers, containers and models)
for i in $(seq 1 60); do getent hosts archive.ubuntu.com >/dev/null && break; [ $i = 1 ] && say "Waiting for the network..."; sleep 5; done
getent hosts archive.ubuntu.com >/dev/null || { warn "No internet connection. Plug in a network cable, then run: sudo bash $D/firstboot/firstboot.sh"; exit 1; }

# ---- disk space: the containers alone are about 30 GB, models come on top
AVAIL=$(df -BG --output=avail / | tail -1 | tr -dc 0-9)
if [ "${AVAIL:-0}" -lt 50 ]; then
  warn "Only ${AVAIL} GB free on this disk. The AI needs about 50 GB (plus 5-20 GB for models)."
  auto || yesno "Only ${AVAIL} GB free on this disk; the AI needs about 50 GB.\n\nContinue anyway?" no || exit 1
fi

# ---- 1. questions
. "$D/edition/questions.sh"

# ---- 2. install
clear; say "Installing. This takes 15-60 minutes depending on your internet; you can leave it running."
FAIL=0
step "Updating Ubuntu's package list"            apt_q update || FAIL=1
step "Finding your graphics cards"               bash "$D/gpu/detect.sh" || FAIL=1
. "$ETC/gpu.env"; say "  found: ${GPU_SUMMARY:-no graphics card for AI (CPU only)}   profile: $GPU_PROFILE"
step "Installing graphics drivers ($GPU_PROFILE)" bash "$D/gpu/install.sh" || FAIL=1
step "Installing Docker"                          bash "$D/base/install-base.sh" || FAIL=1
bash "$D/edition/install.sh" || FAIL=1
# RTX 20/30/40: the tensor-rate unlock is switched on automatically (undo: sudo jarvis-gpu-unlock remove)
if [ -n "${NV_UNLOCK_SLOTS:-}" ] && [ "${GPU_UNLOCK:-yes}" != no ] && ! auto; then
  step "RTX AI-rate unlock (card: $NV_UNLOCK_SLOTS)" bash "$D/gpu/jarvis-gpu-unlock" --yes \
    || warn "  The RTX unlock did not install (the AI still works). Try later: sudo jarvis-gpu-unlock"
  say "  The unlocked card runs hotter: keep its fans clear. Undo any time: sudo jarvis-gpu-unlock remove"
  if [ -s "$ETC/mok-code.txt" ]; then
    yesno "Secure Boot is on, so the restart shows a BLUE screen (MOK management).\n\nChoose: Enroll MOK > Continue > Yes, then type this code:\n\n        $(cat "$ETC/mok-code.txt")\n\nand choose Reboot. (Write it down. If you miss it, the AI still works without the unlock.)\n\nGot it?" yes || true
  fi
fi
step "Download page for the apps"                 bash "$D/web/install-web.sh" || FAIL=1
bash "$D/firstboot/show-url.sh" install

if [ $FAIL = 0 ]; then
  touch /var/lib/jarvis/firstboot.done
  systemctl disable jarvis-firstboot.service >/dev/null 2>&1
  say "All done."
else
  warn "Some steps failed (see $LOG). Fix the cause, then run: sudo bash $D/firstboot/firstboot.sh"
fi
if grep -qi microsoft /proc/version 2>/dev/null; then :   # Windows (WSL2): Windows owns restarts
elif [ -f /var/run/reboot-required ] || [ -f "$ETC/reboot-needed" ]; then
  if auto; then warn "A restart is needed for the graphics driver (test build: not restarting)."
  elif yesno "A restart is needed to load the graphics driver.\n\nRestart now?" yes; then rm -f "$ETC/reboot-needed"; systemctl reboot; fi
fi
auto || { echo; read -r -p "Press Enter for the login prompt..." _ < /dev/tty1 || true; }
exit 0
