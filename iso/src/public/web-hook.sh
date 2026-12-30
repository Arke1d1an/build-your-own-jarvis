#!/bin/bash
# Public: serves the download page from the proxy's extra folder (mounted at /etc/caddy/extra)
. /opt/jarvis-installer/lib.sh
W=$1; S=/opt/jarvis-ai/stack; G=$S/caddy-extra/get
rm -rf $G; mkdir -p $G; cp -a "$W/." $G/
# the proxy publishes its PUBLIC root certificate (never the key) to /data/public/root.crt
P=$(cd $S && docker compose -p "$(grep ^COMPOSE_PROJECT_NAME= .env | cut -d= -f2)" ps -q proxy)
for i in $(seq 1 40); do docker exec "$P" test -f /data/public/root.crt && break; sleep 3; done
docker exec "$P" cat /data/public/root.crt > $G/root-ca.crt 2>/dev/null || rm -f $G/root-ca.crt
python3 "$D/web/make-page.py" $G "$(. $ETC/answers.env; echo "$AI_NAME")" "$(cat $ETC/url.txt 2>/dev/null || echo https://$(hostname -I | awk '{print $1}')/)"
# links to the extras on the start page
sed -i 's#<div class="grid">#<p><a class="btn" href="/hud/world/map">World Watch</a> <a class="btn" href="/room/">Trading room</a></p><div class="grid">#' $G/index.html
chmod -R a+rX $G
docker exec "$P" caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
