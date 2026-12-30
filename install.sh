#!/bin/sh
# Build Your Own Jarvis - installer for Linux and macOS.
#   In a downloaded copy:   sh install.sh            (questions)      sh install.sh --yes --name Friday   (no questions)
#   One line:               curl -fsSL https://raw.githubusercontent.com/Arke1d1an/build-your-own-jarvis/main/install.sh | sh
# It only needs Python 3 (installed for you if missing - you type your own password for sudo) and then sets up Docker.
set -eu
REPO="https://github.com/Arke1d1an/build-your-own-jarvis"
DIR="${BYOJ_DIR:-$HOME/build-your-own-jarvis}"

here="$(cd "$(dirname "$0")" 2>/dev/null && pwd || echo .)"
if [ -f "$here/installer/jarvis_setup.py" ]; then
  DIR="$here"
else
  echo "Downloading Build Your Own Jarvis to $DIR ..."
  if command -v git >/dev/null 2>&1; then
    if [ -d "$DIR/.git" ]; then git -C "$DIR" pull --ff-only; else git clone --depth 1 "$REPO" "$DIR"; fi
  else
    mkdir -p "$DIR"
    curl -fsSL "$REPO/archive/refs/heads/main.tar.gz" | tar -xz --strip-components=1 -C "$DIR"
  fi
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is needed. Installing it (you may be asked for your password)..."
  if command -v apt-get >/dev/null 2>&1; then sudo apt-get update -qq && sudo apt-get install -y python3
  elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y python3
  elif command -v pacman >/dev/null 2>&1; then sudo pacman -S --noconfirm python
  elif command -v zypper >/dev/null 2>&1; then sudo zypper install -y python3
  elif command -v apk >/dev/null 2>&1; then sudo apk add python3
  elif [ "$(uname)" = "Darwin" ]; then xcode-select --install 2>/dev/null || true; echo "Finish the Apple tools install, then run this again."; exit 1
  else echo "Please install Python 3 and run this again."; exit 1
  fi
fi

chmod +x "$DIR/jarvisctl" 2>/dev/null || true
# A piped install (curl | sh) has no keyboard on stdin; give the wizard the terminal.
if [ ! -t 0 ] && (exec < /dev/tty) 2>/dev/null; then exec python3 "$DIR/installer/jarvis_setup.py" install "$@" < /dev/tty
else exec python3 "$DIR/installer/jarvis_setup.py" install "$@"
fi
