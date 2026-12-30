# Shared helpers for the first-boot scripts (sourced, runs as root).
D=/opt/jarvis-installer
ETC=/etc/jarvis
LOG=/var/log/jarvis-firstboot.log
mkdir -p "$ETC"; chmod 755 "$ETC"
. "$D/edition.env"
# answers.env exists only on --test builds: every question then takes its answer from that file
ANSWERS=$D/answers.env
[ -f "$ANSWERS" ] && . "$ANSWERS"
TITLE=${TITLE:-"Jarvis setup"}
# The person who made their account in the installer (first normal user)
OWNER_USER=$(getent passwd | awk -F: '$3>=1000 && $3<60000 {print $1; exit}')
OWNER_HOME=$(getent passwd "$OWNER_USER" | cut -d: -f6)

auto() { [ -f "$ANSWERS" ]; }
say()  { printf '\033[1;36m%s\033[0m\n' "$*"; echo "[$(date -u +%FT%TZ)] $*" >> "$LOG"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; echo "[$(date -u +%FT%TZ)] WARN $*" >> "$LOG"; }

# ask VAR "question" "default"   (keeps VAR if it is already set, e.g. from answers.env)
ask() {
  local var=$1 q=$2 def=${3:-} v
  [ -n "${!var:-}" ] && return 0
  if auto; then printf -v "$var" '%s' "$def"; return 0; fi
  v=$(whiptail --title "$TITLE" --inputbox "$q" 14 76 "$def" 3>&1 1>&2 2>&3) || v=$def
  printf -v "$var" '%s' "$v"
}
# secret VAR "question": typed by the person, never shown, never logged. Empty = skip.
secret() {
  local var=$1 q=$2 v=""
  [ -n "${!var:-}" ] && return 0
  if auto; then printf -v "$var" '%s' ""; return 0; fi
  v=$(whiptail --title "$TITLE" --passwordbox "$q\n\n(Leave empty to skip. You can add it later.)" 14 76 3>&1 1>&2 2>&3) || v=""
  printf -v "$var" '%s' "$v"
}
# choose VAR "question" default tag "text" tag "text" ...
choose() {
  local var=$1 q=$2 def=$3; shift 3; local v
  [ -n "${!var:-}" ] && return 0
  if auto; then printf -v "$var" '%s' "$def"; return 0; fi
  v=$(whiptail --title "$TITLE" --default-item "$def" --menu "$q" 20 78 10 "$@" 3>&1 1>&2 2>&3) || v=$def
  printf -v "$var" '%s' "$v"
}
yesno() { # yesno "question" default(yes|no) -> 0 for yes
  local q=$1 def=${2:-yes}
  if auto; then [ "$def" = yes ]; return; fi
  if [ "$def" = no ]; then whiptail --title "$TITLE" --defaultno --yesno "$q" 14 76; else whiptail --title "$TITLE" --yesno "$q" 14 76; fi
}
info() { auto || whiptail --title "$TITLE" --msgbox "$1" 20 78; }

# step "what" command...   runs quietly into the log, shows OK/FAILED
step() {
  local what=$1; shift
  printf '  %-58s' "$what ..."
  echo "=== $what" >> "$LOG"
  if "$@" >> "$LOG" 2>&1; then printf '\033[32mOK\033[0m\n'; return 0
  else printf '\033[31mFAILED\033[0m (see %s)\n' "$LOG"; return 1; fi
}
apt_q() { DEBIAN_FRONTEND=noninteractive apt-get -y -q -o Dpkg::Options::=--force-confold "$@"; }
# install what exists of a package list (names change between Ubuntu releases)
apt_some() { local ok=""; for p in "$@"; do apt-cache show "$p" >/dev/null 2>&1 && ok="$ok $p"; done; [ -n "$ok" ] && apt_q install --no-install-recommends $ok; true; }
as_owner() { sudo -u "$OWNER_USER" -H bash -lc "$*"; }
# write a root/owner-only file without the value passing through the command line
put_secret_file() { # path owner mode  (content on stdin)
  local f=$1 o=$2 m=$3; umask 077; mkdir -p "$(dirname "$f")"; cat > "$f"; chmod "$m" "$f"; chown "$o" "$f"
}
