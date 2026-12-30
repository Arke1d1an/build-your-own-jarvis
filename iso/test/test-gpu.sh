#!/bin/bash
# Runs gpu/detect.sh against saved lspci listings and checks the profile/backend it picks.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); DET=$HERE/../src/common/gpu/detect.sh; F=$HERE/gpu-fixtures
T=$(mktemp -d); FAIL=0
check() { # fixture expected_profile expected_backend expected_unlock(yes/no)
  OUT=$T/$1.env JARVIS_LSPCI_FILE=$F/$1.txt bash "$DET" >/dev/null || { echo "FAIL $1: detect.sh crashed"; FAIL=1; return; }
  . "$T/$1.env"; u=$([ -n "$NV_UNLOCK_SLOTS" ] && echo yes || echo no)
  if [ "$GPU_PROFILE/$LLM_BACKEND/$u" = "$2/$3/$4" ]; then printf 'ok   %-22s %s/%s unlock=%s  (%s)\n' "$1" "$2" "$3" "$4" "$GPU_SUMMARY"
  else printf 'FAIL %-22s got %s/%s unlock=%s, wanted %s/%s unlock=%s\n' "$1" "$GPU_PROFILE" "$LLM_BACKEND" "$u" "$2" "$3" "$4"; FAIL=1; fi
}
check nvidia-3060        nvidia cuda   yes
check nvidia-5090        nvidia cuda   no
check amd-7900xtx        amd    rocm   no
check intel-arc-b580     intel  vulkan no
check intel-igpu-only    cpu    cpu    no
check amd-plus-nvidia    mixed  vulkan yes
check arc-plus-amd       mixed  vulkan no
check arc-plus-nvidia    mixed  vulkan yes
check igpu-plus-nvidia   nvidia cuda   yes
check apu-plus-nvidia    nvidia cuda   yes
check vm-none            cpu    cpu    no
rm -rf "$T"; [ $FAIL = 0 ] && echo "all GPU fixtures passed" || { echo "GPU fixture tests FAILED"; exit 1; }
