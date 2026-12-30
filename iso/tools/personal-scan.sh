#!/bin/bash
# Public edition and public repo only: fails if the owner's personal details slipped in.
# The words to look for live OUTSIDE the project (never published): $JARVIS_PRIVATE_TERMS,
# default ~/.config/jarvis-iso/personal-terms.txt, one extended regex per line.
set -uo pipefail
DIR=${1:?dir}; TERMS=${JARVIS_PRIVATE_TERMS:-$HOME/.config/jarvis-iso/personal-terms.txt}
[ -s "$TERMS" ] || { echo "  personal scan: no list at $TERMS - refusing to build a public image without it"; exit 1; }
RE=$(grep -vE '^\s*(#|$)' "$TERMS" | paste -sd'|')
hits=$(grep -rInEi --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=downloads --exclude='*.iso' -e "$RE" "$DIR" 2>/dev/null || true)
if [ -n "$hits" ]; then
  echo "$hits" | sed "s#^$DIR/#  PERSONAL? #" | cut -c1-200
  echo "  personal scan FAILED: remove the lines above"; exit 1
fi
echo "  personal scan: clean ($(grep -cvE '^\s*(#|$)' "$TERMS") terms)"
