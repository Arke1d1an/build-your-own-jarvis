#!/bin/bash
# Finds graphics cards and picks how the local AI should use them. Writes /etc/jarvis/gpu.env.
#   GPU_PROFILE  nvidia | amd | intel | mixed | cpu
#   LLM_BACKEND  cuda | rocm | vulkan | cpu      (mixed vendors -> vulkan: one backend that drives every vendor's card)
# Test with a saved listing:  JARVIS_LSPCI_FILE=fixtures/mixed.txt OUT=/tmp/gpu.env detect.sh
set -euo pipefail
OUT=${OUT:-/etc/jarvis/gpu.env}
if [ -n "${JARVIS_LSPCI_FILE:-}" ]; then L=$(cat "$JARVIS_LSPCI_FILE"); else L=$(lspci -Dnn 2>/dev/null || true); fi
# display classes: 0300 VGA, 0302 3D controller, 0380 other display
G=$(printf '%s\n' "$L" | grep -E '\[03(00|02|80)\]' || true)
NV=0; AMD=0; INTEL=0; ARC=0; UNLOCK=""; LIST=""; SUM=""
while IFS= read -r line; do
  [ -z "$line" ] && continue
  slot=${line%% *}
  ids=$(printf '%s' "$line" | grep -oE '\[[0-9a-f]{4}:[0-9a-f]{4}\]' | tail -1 | tr -d '[]')
  ven=${ids%%:*}; dev=${ids##*:}
  name=$(printf '%s' "$line" | sed -E 's/^[^ ]+ [^:]+: //; s/ \[[0-9a-f]{4}:[0-9a-f]{4}\].*$//; s/ \(rev [0-9a-f]+\)//')
  case $ven in
    10de) NV=$((NV+1)); v=nvidia
          # GeForce RTX 20/30/40 can take the optional tensor-rate unlock (github.com/Zagitta/gpu-unlock); not RTX 50
          printf '%s' "$name" | grep -qE 'RTX (20|30|40)[5-9]0|TITAN RTX' && UNLOCK="$UNLOCK $slot" ;;
    1002) # Ryzen processor graphics (APU iGPU) is listed but not used for models, like a plain Intel iGPU
          if printf '%s' "$name" | grep -qE 'Raphael|Rembrandt|Cezanne|Renoir|Lucienne|Picasso|Barcelo|Mendocino|Granite Ridge|Phoenix|Hawk Point|Krackan'; then
            v=amd-igpu; APU=$((${APU:-0}+1))
          else AMD=$((AMD+1)); v=amd; fi ;;
    8086) INTEL=$((INTEL+1)); v=intel
          # Arc discrete (DG2 56xx, Battlemage e20x/e21x) and Arc-class iGPUs (Meteor/Lunar/Arrow Lake 7dxx, 64xx)
          case $dev in 56*|e20*|e21*|7d*|64*|b0*) ARC=$((ARC+1)); v=intel-arc ;; esac ;;
    *) continue ;;
  esac
  LIST="$LIST$slot $v $ven:$dev $name|"
  SUM="$SUM${SUM:+, }$name"
done <<< "$G"

# Windows (WSL2): no PCI list; the Windows driver brings CUDA (NVIDIA) or Direct3D 12 for Vulkan (any vendor)
WSL=0
if [ -z "${JARVIS_LSPCI_FILE:-}" ] && grep -qi microsoft /proc/version 2>/dev/null; then
  WSL=1
  if [ -x /usr/lib/wsl/lib/nvidia-smi ]; then
    while IFS= read -r n; do NV=$((NV+1)); LIST="${LIST}wsl nvidia - $n|"; SUM="$SUM${SUM:+, }$n"; done < <(/usr/lib/wsl/lib/nvidia-smi --query-gpu=name --format=csv,noheader)
  elif [ -e /dev/dxg ]; then ARC=1; LIST="wsl d3d12 - Windows GPU (Vulkan through Direct3D 12)|"; SUM="Windows GPU (Vulkan via D3D12)"; fi
  UNLOCK=""   # the unlock is a Linux kernel module: not possible under Windows
fi
# A plain Intel iGPU (not Arc) is not worth running models on; it still shows in the list
INTEL_AI=$ARC
VENDORS=$(( (NV>0) + (AMD>0) + (INTEL_AI>0) ))
if   [ $VENDORS -ge 2 ]; then PROFILE=mixed;  BACKEND=vulkan
elif [ $NV -gt 0 ];      then PROFILE=nvidia; BACKEND=cuda
elif [ $AMD -gt 0 ];     then PROFILE=amd;    BACKEND=rocm
elif [ $INTEL_AI -gt 0 ]; then PROFILE=intel; BACKEND=vulkan
else PROFILE=cpu; BACKEND=cpu; fi
# In a mixed box with NVIDIA, CUDA on the NVIDIA card is the fastest single choice; Vulkan pools every card.
# MIXED_PRIMARY lets "jarvis-gpu mode" switch between the two later.
PRIMARY=""
if [ $PROFILE = mixed ]; then if [ $NV -gt 0 ]; then PRIMARY=cuda; else PRIMARY=rocm; fi; fi
mkdir -p "$(dirname "$OUT")"
cat > "$OUT" <<EOF
# written by gpu/detect.sh $(date -u +%FT%TZ)
GPU_PROFILE=$PROFILE
LLM_BACKEND=$BACKEND
MIXED_PRIMARY=$PRIMARY
HAS_NVIDIA=$NV
HAS_AMD=$AMD
HAS_INTEL=$INTEL
INTEL_ARC=$ARC
NV_UNLOCK_SLOTS="${UNLOCK# }"
IN_WSL=$WSL
GPU_LIST="${LIST%|}"
GPU_SUMMARY="$SUM"
EOF
cat "$OUT"
