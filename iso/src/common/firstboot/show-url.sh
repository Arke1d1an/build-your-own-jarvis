#!/bin/bash
# Shows the address on the console (now, and above every login prompt) and writes it to /etc/jarvis/url.txt
. /opt/jarvis-installer/lib.sh
IP=$(ip -4 route get 1.1.1.1 2>/dev/null | awk '{for(i=1;i<NF;i++) if($i=="src") print $(i+1)}')
NAME=$(. "$ETC/answers.env" 2>/dev/null; echo "${AI_NAME:-Jarvis}")
echo "https://${IP:-this-computer}/" > "$ETC/url.txt"
mkdir -p /etc/issue.d
cat > /etc/issue.d/jarvis.issue <<EOF

  $NAME is at:   https://\4/           (apps: https://\4/get/)
  The browser warns about the certificate the first time: it is $NAME's own. Continue.

EOF
[ "${1:-}" = install ] || exit 0
cat <<EOF

  ==================================================================
    $NAME is ready at:      https://${IP:-?}/
    Download the apps:      https://${IP:-?}/get/
  ==================================================================
  1. Open the address in a browser on any computer at home.
  2. Create the first account: it becomes the owner (admin).
  3. The /get/ page has Download buttons for Windows, Mac and Linux.

EOF
