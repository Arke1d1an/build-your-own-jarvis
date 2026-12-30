#!/bin/bash
# Build time: puts the desktop apps (Windows, Mac, Linux) and the Android app into <out> for the /get/ page.
#   personal: the owner's existing Jarvis builds (~/jarvis-installer-build, ~/android-build/dl)
#   public  : the Build Your Own Jarvis desktop app, packed into the official Electron 45.5.0 runtimes
set -euo pipefail
ED=$1; OUT=$2; CACHE=$3
EV=45.5.0; EZ=$CACHE/electron; mkdir -p "$OUT" "$EZ"
IB=$HOME/jarvis-installer-build
if [ "$ED" = personal ]; then
  cp "$IB/desktop/Jarvis-win-x64.zip" "$OUT/"
  cp "$IB/desktop/out/"Jarvis-{linux-x64,mac-arm64,mac-x64}.tar.gz "$OUT/"
  a=$(ls -t "$HOME"/android-build/dl/Jarvis-*.apk | head -1); cp "$a" "$OUT/"
  exit 0
fi
# public: Electron zips (checked against Electron's published SHA-256 list)
SUMS=$EZ/SHASUMS256.txt
[ -s "$SUMS" ] || curl -fsSL -o "$SUMS" https://github.com/electron/electron/releases/download/v$EV/SHASUMS256.txt
for p in win32-x64 linux-x64 darwin-arm64 darwin-x64; do
  z=electron-v$EV-$p.zip
  if [ ! -f "$EZ/$z" ]; then
    if [ -f "$IB/downloads/mac/$z" ]; then cp -L "$IB/downloads/mac/$z" "$EZ/"
    elif [ -f "$IB/downloads/linux/$z" ]; then cp "$IB/downloads/linux/$z" "$EZ/"
    else curl -fsSL -o "$EZ/$z" https://github.com/electron/electron/releases/download/v$EV/$z; fi
  fi
  ( cd "$EZ" && grep " \*\?$z\$" SHASUMS256.txt | sed 's/ \*/  /' | sha256sum -c - >/dev/null ) || { echo "checksum failed: $z"; exit 1; }
done
python3 "$(dirname "$0")/pack-electron.py" "$EZ" "$EV" "${REPO:?}/apps/desktop" "$OUT"
# Android: the BYOJ 3.0.0 APK built from apps/android of the public repo (tools/build-apk.sh puts it in the cache);
# else the published release
if [ -s "$CACHE/Assistant-3.0.0.apk" ]; then cp "$CACHE/Assistant-3.0.0.apk" "$OUT/"
else curl -fsSL -o "$OUT/Assistant-3.0.0.apk" https://github.com/Arke1d1an/build-your-own-jarvis/releases/download/v3.0.0/Assistant-3.0.0.apk || true; fi
