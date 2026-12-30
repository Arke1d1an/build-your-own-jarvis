#!/bin/bash
# Public edition: installs Build Your Own Jarvis (the Jarvis project) with the wizard's answers, plus
# World Watch, the trading room, the GPU backend for the local AI and any paid helpers the person added.
set -uo pipefail
. /opt/jarvis-installer/lib.sh
. "$ETC/answers.env"; . "$ETC/gpu.env"
A=/opt/jarvis-ai; S=$A/stack; E=$D/edition
BACKEND=$(cat "$ETC/llm-backend" 2>/dev/null || echo "$LLM_BACKEND")

copy_app() {
  mkdir -p $A; cp -a "$D/payload/byoj/." $A/; chmod 755 $A/jarvisctl $A/install.sh
  mkdir -p $S/iso; cp -a "$E/worldwatch" "$E/tradingroom" $S/iso/
  # names come in through the environment, so any character in them is safe
  ROOM_NAME="$ROOM_NAME" C1="$CREW_1" C2="$CREW_2" C3="$CREW_3" C4="$CREW_4" python3 - "$S/iso/tradingroom/room.json" <<'PY'
import json, os, sys
e = os.environ
crew = [(e["C1"], "Scout"), (e["C2"], "Analyst"), (e["C3"], "Risk"), (e["C4"], "Trader")]
json.dump({"room": e["ROOM_NAME"] or "Trading Room", "crew": [{"name": n or r, "role": r} for n, r in crew]}, open(sys.argv[1], "w"), indent=1)
PY
}
home_point() {   # city -> rough lat/lon (2 decimals), once, from OpenStreetMap Nominatim
  WW_HOME="0,0,home"
  [ -n "${HOME_PLACE:-}" ] || return 0
  local r; r=$(curl -fsS -G -A "JarvisProjectSetup/3.0" --data-urlencode "q=$HOME_PLACE" --data "format=json&limit=1" \
    https://nominatim.openstreetmap.org/search) || return 0
  WW_HOME=$(printf '%s' "$r" | python3 -c 'import json,re,sys; d=json.load(sys.stdin)[0]; print("%.2f,%.2f,%s" % (float(d["lat"]), float(d["lon"]), re.sub(r"[^\w .-]", "", d["display_name"].split(",")[0])[:40]))' 2>/dev/null || echo "0,0,home")
}
providers() {   # paid helpers -> Open WebUI connections (OpenAI-compatible endpoints); keys stay in root-only files
  . "$ETC/providers.env"
  local urls="" keys=""
  add() { [ -n "$2" ] && { urls="$urls${urls:+;}$1"; keys="$keys${keys:+;}$2"; }; return 0; }
  add https://api.anthropic.com/v1/ "${ANTHROPIC_KEY:-}"
  add https://api.x.ai/v1 "${XAI_KEY:-}"
  add https://api.perplexity.ai "${PPLX_KEY:-}"
  add https://api.openai.com/v1 "${OPENAI_KEY:-}"
  add https://generativelanguage.googleapis.com/v1beta/openai "${GEMINI_KEY:-}"
  # the installer keeps unknown settings in stack/.env (root-only, mode 600)
  umask 077; touch $S/.env; chmod 600 $S/.env
  sed -i '/^ENABLE_OPENAI_API=/d;/^OPENAI_API_BASE_URLS=/d;/^OPENAI_API_KEYS=/d' $S/.env
  { echo "ENABLE_OPENAI_API=$([ -n "$urls" ] && echo true || echo false)"
    echo "OPENAI_API_BASE_URLS=$urls"; echo "OPENAI_API_KEYS=$keys"; } >> $S/.env
  umask 022
}
override() {
  local fast=${TEST_MODEL:-llama3.2:3b} dflt enc=libx264
  if [ "$BRAIN" = local ]; then
    if [ "$BACKEND" != cpu ] && [ -z "${TEST_MODEL:-}" ]; then dflt=qwen3:8b; else dflt=$fast; fi
  else dflt=assistant_brain.assistant; fi
  [ "$HAS_NVIDIA" -gt 0 ] && enc=h264_nvenc
  cat > $S/docker-compose.local-iso.yml <<EOF
# Added by the Jarvis ISO: World Watch, the trading room, paid helpers. Rewritten by the ISO installer.
services:
  openwebui:
    environment:
      DEFAULT_MODELS: "$dflt"
      ENABLE_OPENAI_API: "\${ENABLE_OPENAI_API:-false}"
      OPENAI_API_BASE_URLS: "\${OPENAI_API_BASE_URLS:-}"
      OPENAI_API_KEYS: "\${OPENAI_API_KEYS:-}"
  worldwatch:
    restart: unless-stopped
    build: ./iso/worldwatch
    image: jarvis-worldwatch:local
    environment: { WW_BIND: 0.0.0.0, WW_HOME: "$WW_HOME", WW_TV_ENCODER: "$enc", TZ: "\${TZ:-UTC}" }
    tmpfs: [ /dev/shm/worldtv ]
  tradingroom:
    restart: unless-stopped
    image: python:3.12-slim
    working_dir: /app
    command: ["sh", "-c", "[ -f /data/room.json ] || cp /app/room.json /data/; exec python /app/room.py"]
    environment: { ROOM_BIND: 0.0.0.0, ROOM_DATA: /data, OLLAMA_URL: "http://ollama:11434", ROOM_MODEL: "$fast" }
    volumes: [ "./iso/tradingroom:/app:ro", "room-data:/data" ]
volumes:
  room-data:
EOF
  cp "$E/iso.caddy" $S/caddy-extra/iso.caddy
}
byoj() {
  local ts=--no-tailscale; [ "$TAILSCALE" = yes ] && ts=--tailscale
  cd $A && python3 installer/jarvis_setup.py install --yes --name "$AI_NAME" --owner "$OWNER" --voice bm_george --ollama $ts
  docker builder prune -af >/dev/null 2>&1 || true   # build cache is ~2 GB and not needed afterwards
}
voice() {   # the wizard's voice (a blend) replaces the installer's default
  sed -i "s/^JARVIS_VOICE=.*/JARVIS_VOICE=$VOICE/" $S/.env
  sed -i "s/^JARVIS_FAST_MODEL=.*//" $S/.env; echo "JARVIS_FAST_MODEL=${TEST_MODEL:-llama3.2:3b}" >> $S/.env
  cd $A && python3 installer/jarvis_setup.py start
}
models() {
  local list="${TEST_MODEL:-llama3.2:3b}"
  [ "$BACKEND" != cpu ] && [ -z "${TEST_MODEL:-}" ] && list="$list qwen3:8b"
  local c; c=$(docker ps -q --filter "label=com.docker.compose.project=$(grep ^COMPOSE_PROJECT_NAME= $S/.env | cut -d= -f2)" \
                  --filter label=com.docker.compose.service=ollama | head -1)
  [ -n "$c" ] || return 1
  for m in $list; do docker exec "$c" ollama pull "$m" 2>&1 | tail -n 2 || return 1; done
}
claude_plan() { [ "${CLAUDE_HOW:-}" = plan ] || return 0
  say "  To use your Claude plan: run   cd $A && sudo ./jarvisctl login   (it opens a sign-in link)"; }

if [ "${1:-}" = --providers-only ]; then providers; cd $A && python3 installer/jarvis_setup.py start; exit; fi

firewall() {   # 3.0: let the apps' Find on my network (udp/47474) through, if a firewall is on
  if command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then   # home networks only
    for n in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10; do ufw allow from $n to any port 47474 proto udp comment "Find on my network" >/dev/null; done
  fi
}
step "Copying $AI_NAME's software"                     copy_app || exit 1
home_point
step "Paid helpers (${PROVIDERS:-none})"                 providers
step "World Watch and the trading room"                  override
step "Local AI on the graphics card ($BACKEND)"          bash "$E/gpu-override.sh" "$BACKEND" norestart
step "Building and starting $AI_NAME (downloads 3-6 GB)" byoj || exit 1
step "Find on my network (for the apps)"               firewall
step "Voice: $VOICE_KIND"                                voice
step "Local AI models"                                   models
claude_plan
install -m 755 "$E/jarvis-ai" /usr/local/bin/jarvis-ai
exit 0
