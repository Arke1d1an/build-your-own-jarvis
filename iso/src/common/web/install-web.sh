#!/bin/bash
# Puts the app downloads + start page at https://<address>/get/ (the edition's web-hook.sh wires it into Caddy).
set -uo pipefail
. /opt/jarvis-installer/lib.sh
W=/srv/jarvis-get; mkdir -p $W
cp -a "$D/downloads/." $W/ 2>/dev/null || true
NAME=$(. "$ETC/answers.env" 2>/dev/null; echo "${AI_NAME:-Jarvis}")
python3 "$D/web/make-page.py" "$W" "$NAME" "$(cat $ETC/url.txt 2>/dev/null || echo https://$(hostname -I | awk '{print $1}')/)"
chmod -R a+rX $W
bash "$D/edition/web-hook.sh" "$W"
