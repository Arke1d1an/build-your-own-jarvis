#!/bin/bash
# Build time: the public payload = the sanitized GitHub project (repo/, committed files only) + ISO extras.
set -euo pipefail
P=${1:?payload dir}; HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$P/byoj"
git -C "${REPO:?}" archive --format=tar HEAD | tar -C "$P/byoj" -xf -
# the edition folder already holds worldwatch/ and tradingroom/ (copied by build.sh from src/public)
echo "byoj $(git -C "$REPO" describe --tags --always --dirty)" > "$P/VERSIONS"
