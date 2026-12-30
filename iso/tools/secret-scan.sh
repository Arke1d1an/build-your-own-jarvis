#!/bin/bash
# Fails the build if anything that looks like a password, key or token is in the staged ISO tree.
# Prints only WHERE it found something and what kind, never the value itself.
set -uo pipefail
DIR=${1:?stage dir}; ALLOW=${2:-/dev/null}   # optional list of "path|kind" lines checked by hand
PATTERNS='
anthropic|sk-ant-[A-Za-z0-9_-]{20,}
openai|sk-(proj-)?[A-Za-z0-9_-]{32,}
xai|xai-[A-Za-z0-9]{20,}
perplexity|pplx-[A-Za-z0-9]{20,}
github|(gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})
aws|AKIA[0-9A-Z]{16}
google|AIza[0-9A-Za-z_-]{35}
slack|xox[baprs]-[A-Za-z0-9-]{10,}
telegram|[0-9]{8,10}:AA[A-Za-z0-9_-]{30,}
tailscale|tskey-[a-z]+-[A-Za-z0-9]{10,}
private-key|-----BEGIN [A-Z ]*PRIVATE KEY-----
hdhomerun|DeviceAuth[=:" ]+[A-Za-z0-9]{8,}
android-keystore|(storePassword|keyPassword)[[:space:]]*=[[:space:]]*[^[:space:]$]+
generic|(api[_-]?key|secret|token|passw(or)?d)["'\'']?[[:space:]]*[:=][[:space:]]*["'\'']?[A-Za-z0-9_/+=-]{24,}
'
BAD=0
while IFS='|' read -r kind re; do
  [ -n "$kind" ] || continue
  hits=$(grep -rIlE --exclude='*.iso' --exclude-dir=node_modules -e "$re" "$DIR" 2>/dev/null | grep -v '/downloads/' || true)
  # whitelist: placeholders and examples that only LOOK like keys
  for f in $hits; do
    grep -qxF "${f#$DIR/}|$kind" "$ALLOW" 2>/dev/null && { echo "  allowed (checked by hand): [$kind] ${f#$DIR/}"; continue; }
    if grep -IE -e "$re" "$f" | grep -qvE 'example|EXAMPLE|xxxx|XXXX|your[-_]?key|<[a-z_ -]+>|\$\{|placeholder|REPLACE'; then
      echo "  SECRET? [$kind] in ${f#$DIR/}"; BAD=1
    fi
  done
done <<< "$PATTERNS"
# files that must never be shipped, whatever is inside
names=$(find "$DIR" \( -name secrets.env -o -name .env -o -name '*.key' -o -name 'id_ed25519' -o -name 'id_rsa' -o -name 'id_ecdsa' \
   -o -name '.credentials.json' -o -name 'credentials.json' -o -name '*.keystore' -o -name '*.jks' -o -name '*.p12' -o -name rclone.conf \) 2>/dev/null)
for f in $names; do echo "  FORBIDDEN FILE: ${f#$DIR/}"; BAD=1; done
[ $BAD = 0 ] && echo "  secret scan: clean" || { echo "  secret scan FAILED: fix the files above (or add them to the exclude list)"; exit 1; }
