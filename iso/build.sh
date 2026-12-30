#!/bin/bash
# Builds a bootable Jarvis installer ISO from the official Ubuntu 26.04.1 Server ISO.
#   ./build.sh personal          the owner's Jarvis (NEVER publish this one)
#   ./build.sh public            blank AI with a first-boot wizard (safe to share)
#   ./build.sh <edition> --test  same, but the disk is picked automatically and answers come from test/answers.env
#                                (for VM tests only: it erases the VM's first disk without asking)
# Runs on Jarvis as a normal user with Docker (no sudo). Output: out/<name>.iso + .sha256
set -euo pipefail
ED=${1:?usage: build.sh personal|public [--test]}; TEST=${2:-}
[ "$ED" = personal ] || [ "$ED" = public ] || { echo "edition must be personal or public"; exit 1; }
[ -d "src/$ED" ] || { echo "src/$ED is not in this copy (only the public edition is published)"; exit 1; }
HERE=$(cd "$(dirname "$0")" && pwd); cd "$HERE"
VERSION=$(cat VERSION)
export REPO=$HERE/repo      # the public GitHub project (sanitized), used by the public edition
BASE=cache/ubuntu-26.04.1-live-server-amd64.iso
BASE_SHA=cc8a95cde20f6ced61a322420de00f10cc3c90ced545daa46cb9c1a117f1d927
NAME=$([ "$ED" = personal ] && echo "jarvis-personal" || echo "jarvis-public")-$VERSION$([ -n "$TEST" ] && echo "-test" || true)
STAGE=stage/$ED; J=$STAGE/jarvis
log() { printf '\033[36m== %s\033[0m\n' "$*"; }

log "checking the Ubuntu base image"
[ -f "$BASE" ] || curl -fL -o "$BASE" https://releases.ubuntu.com/26.04/ubuntu-26.04.1-live-server-amd64.iso
[ -f "$BASE.ok" ] || { echo "$BASE_SHA  $BASE" | sha256sum -c - && touch "$BASE.ok"; }

log "builder image"
docker image inspect jarvis-iso-builder:1 >/dev/null 2>&1 || docker build -q -t jarvis-iso-builder:1 builder
B() { docker run --rm --user "$(id -u):$(id -g)" -v "$HERE:/w" -w /w jarvis-iso-builder:1 "$@"; }

log "staging /jarvis for the $ED edition"
rm -rf "$STAGE"; mkdir -p "$J/edition" "$J/payload" "$J/downloads"
cp -a src/common/. "$J/"; rm -f "$J"/downloads/*.sh "$J"/downloads/*.py   # build-time helpers, not for the ISO
cp -a "src/$ED/." "$J/edition/"
{ echo "EDITION=$ED"; echo "VERSION=$VERSION"; echo "BUILT=$(date -u +%Y-%m-%dT%H:%MZ)"; echo "TEST=$([ -n "$TEST" ] && echo 1 || echo 0)"; } > "$J/edition.env"
[ -n "$TEST" ] && cp test/answers-$ED.env "$J/answers.env"

if [ "$ED" = personal ]; then
  log "collecting the owner's Jarvis (secrets are left out)"
  grep -E '^(ssh-|ecdsa-)' ~/.ssh/authorized_keys > src/personal/owner-ssh.pub || : > src/personal/owner-ssh.pub
  bash src/personal/collect.sh "$HERE/$J/payload"
else
  log "assembling the public payload"
  bash src/public/assemble.sh "$HERE/$J/payload"
fi

log "desktop apps for the download page"
bash src/common/downloads/fetch-apps.sh "$ED" "$HERE/$J/downloads" "$HERE/cache"

log "safety scans"
bash tools/secret-scan.sh "$STAGE" "src/$ED/secret-allow.txt"
if [ "$ED" = public ]; then bash tools/restricted-scan.sh "$STAGE"; bash tools/personal-scan.sh "$STAGE"; fi

log "installer config (autoinstall + boot menu)"
B xorriso -osirrox on -indev "$BASE" -extract /boot/grub/grub.cfg "$STAGE/grub.orig.cfg" 2>/dev/null
python3 tools/render.py "$ED" "${TEST:+test}" "$STAGE"

log "Windows folder (for people who keep Windows)"
mkdir -p "$STAGE/windows"; cp -a src/windows/. "$STAGE/windows/"
cp -a "src/$ED/windows/." "$STAGE/windows/" 2>/dev/null || true

log "writing out/$NAME.iso"
mkdir -p out; rm -f "out/$NAME.iso"
B xorriso -indev "$BASE" -outdev "out/$NAME.iso" \
  -compliance iso_9660_level=3 -joliet on \
  -map "$STAGE/jarvis" /jarvis \
  -map "$STAGE/windows" /windows \
  -map "$STAGE/autoinstall.yaml" /autoinstall.yaml \
  -map "$STAGE/grub.cfg" /boot/grub/grub.cfg \
  -map "$STAGE/README.txt" /README.txt \
  -boot_image any replay 2>&1 | grep -vE '^xorriso : UPDATE' | tail -5
( cd out && sha256sum "$NAME.iso" > "$NAME.iso.sha256" )
ls -lh "out/$NAME.iso"; cat "out/$NAME.iso.sha256"
log "done"
