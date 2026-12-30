#!/bin/bash
# Public edition and public repo only: fails if any military feature or data slipped in (the owner keeps those out of anything public).
# Usage: restricted-scan.sh <dir>   (binary files and the bundled Electron runtime are skipped)
set -uo pipefail
DIR=${1:?dir}
RE='\bmil(itary)?\b|/mil\b|v2/mil|dbFlags|\bwarheads?\b|nuclear weapons?|\bmissiles?\b|\bartillery\b|\bbunkers?\b|\bICBM\b|\bmortar shells?\b|\bairbase\b|air force base|\bnavy\b|\barmy\b|\bmarines?\b|\bsquawk 7[57]00\b|bomb-threat|stand-off chart|pipe bomb|suicide vest|car bomb|\bblast radius|\bnuclear (explosion|blast|detonation)'
hits=$(grep -rInEi --exclude-dir=.git --exclude-dir=node_modules --exclude-dir=downloads --exclude='*.iso' \
        --exclude=restricted-scan.sh -e "$RE" "$DIR" 2>/dev/null || true)
if [ -n "$hits" ]; then
  echo "$hits" | sed "s#^$DIR/#  MILITARY? #" | cut -c1-200
  echo "  military scan FAILED: remove the lines above"; exit 1
fi
echo "  military scan: clean"
