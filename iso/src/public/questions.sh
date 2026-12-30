# Public edition: the first-boot wizard (sourced by firstboot.sh). Answers go to /etc/jarvis/answers.env,
# keys the person types go to /etc/jarvis/providers.env (root only). Nothing is sent anywhere during the wizard.
NAMES="python3 $D/edition/tradingroom/names.py"
info "Welcome! This computer is about to become your own AI assistant.

A few questions first (about 2 minutes). After that the install runs
by itself: graphics drivers, the AI models, the voice, the apps.

Everything runs on this computer. Paid AI services are optional,
and only if you add your own account key."

ask AI_NAME "What should your AI be called?" "Friday"
AI_NAME=$(printf '%s' "$AI_NAME" | tr -cd '[:alnum:] ._-' | cut -c1-30); AI_NAME=${AI_NAME:-Friday}
ask OWNER "Your first name (so $AI_NAME knows who the owner is):" ""
OWNER=$(printf '%s' "$OWNER" | tr -cd '[:alnum:] ._-' | cut -c1-40)

choose VOICE_KIND "$AI_NAME's voice:" female \
  female "Aoife - warm, gentle British-Isles voice (original blend)" \
  male   "Rowan - calm, low British voice (original blend)" \
  us-f   "Heart - friendly US voice" \
  us-m   "Michael - steady US voice"
# Original voices: weighted blends of Kokoro's stock voices (Apache-2.0). Not modelled on any real person.
case $VOICE_KIND in
  female) VOICE="bf_lily(0.5)+bf_emma(0.3)+bf_alice(0.2)" ;;
  male)   VOICE="bm_george(0.6)+bm_daniel(0.4)" ;;
  us-f)   VOICE="af_heart" ;;
  *)      VOICE="am_michael" ;;
esac

# ---- trading room
ask MOVIE "Trading room and its agents.

Is your crew based on a movie? Type its title for movie-inspired names
(made up, never the film's own character names), or leave empty." ""
ROOM_DEF=$($NAMES room "$MOVIE"); mapfile -t CREW_DEF < <($NAMES crew 4 "$MOVIE")
ask ROOM_NAME "Name of the trading room:" "$ROOM_DEF"
ask CREW_1 "Agent 1 - the Scout (watches the market):" "${CREW_DEF[0]}"
ask CREW_2 "Agent 2 - the Analyst (finds signals):" "${CREW_DEF[1]}"
ask CREW_3 "Agent 3 - the Risk officer (says no):" "${CREW_DEF[2]}"
ask CREW_4 "Agent 4 - the Trader (paper trades only):" "${CREW_DEF[3]}"

# ---- World Watch home point (optional; the browser's location is used when shared)
ask HOME_PLACE "World Watch: your city or town, for weather and emergency places.
Optional. It is looked up once on OpenStreetMap; only a rough position
(about 1 km) is kept, never an address:" ""

# ---- paid helpers (optional)
choose BRAIN "$AI_NAME's brain:" local \
  local   "Local AI only (free, private, runs on this computer)" \
  claude  "Local AI + Claude helping (your Claude account or API key)" \
  more    "Local AI + Claude and/or other services (Grok, Perplexity, OpenAI, Gemini)"
PROVIDERS=""
if [ "$BRAIN" != local ]; then
  choose CLAUDE_HOW "Claude (Anthropic): how do you want to connect it?" plan \
    plan "My Claude Pro/Max plan: sign in after setup (claude login)" \
    key  "An Anthropic API key (billed to your Anthropic account)" \
    none "No Claude"
  [ "$CLAUDE_HOW" = key ] && { secret ANTHROPIC_KEY "Anthropic API key (console.anthropic.com > API keys):"; [ -n "$ANTHROPIC_KEY" ] && PROVIDERS="$PROVIDERS anthropic"; }
  if [ "$BRAIN" = more ]; then
    secret XAI_KEY "xAI Grok API key (console.x.ai):";              [ -n "$XAI_KEY" ] && PROVIDERS="$PROVIDERS xai"
    secret PPLX_KEY "Perplexity API key (perplexity.ai/settings/api):"; [ -n "$PPLX_KEY" ] && PROVIDERS="$PROVIDERS perplexity"
    secret OPENAI_KEY "OpenAI API key (platform.openai.com):";       [ -n "$OPENAI_KEY" ] && PROVIDERS="$PROVIDERS openai"
    secret GEMINI_KEY "Google Gemini API key (aistudio.google.com):"; [ -n "$GEMINI_KEY" ] && PROVIDERS="$PROVIDERS gemini"
  fi
fi
yesno "Private access from your phone anywhere with Tailscale (free account)?

You sign in with your own Tailscale account at the end." no && TAILSCALE=yes || TAILSCALE=no

{ for v in AI_NAME OWNER VOICE_KIND VOICE MOVIE ROOM_NAME CREW_1 CREW_2 CREW_3 CREW_4 HOME_PLACE BRAIN CLAUDE_HOW PROVIDERS TAILSCALE; do
    printf '%s=%q\n' "$v" "${!v:-}"; done; } > "$ETC/answers.env"
# keys: root-only file, written without echoing them anywhere
umask 077
{ for k in ANTHROPIC_KEY XAI_KEY PPLX_KEY OPENAI_KEY GEMINI_KEY; do [ -n "${!k:-}" ] && printf '%s=%s\n' "$k" "${!k}"; done; true; } > "$ETC/providers.env"
chmod 600 "$ETC/providers.env"; umask 022
unset ANTHROPIC_KEY XAI_KEY PPLX_KEY OPENAI_KEY GEMINI_KEY
