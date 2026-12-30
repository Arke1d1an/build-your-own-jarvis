#!/bin/bash
# gpu-override.sh <cuda|rocm|vulkan|cpu> [norestart]
# Writes stack/docker-compose.local-gpu.yml so the local AI (Ollama container) uses the chosen backend:
#   cuda   NVIDIA cards (the installer's own docker-compose.gpu.yml does this part; nothing extra needed)
#   rocm   AMD cards: the ROCm build of Ollama with /dev/kfd + /dev/dri
#   vulkan any vendor, several cards together (AMD + NVIDIA, Intel Arc + AMD, Intel Arc + NVIDIA): Ollama's Vulkan
#          backend (llama.cpp ggml-vulkan) sees every card through Mesa (AMD/Intel) and NVIDIA's Vulkan driver
#   cpu    no GPU
set -uo pipefail
. /etc/jarvis/gpu.env
M=${1:-auto}; [ "$M" = auto ] && M=$LLM_BACKEND
S=/opt/jarvis-ai/stack; F=$S/docker-compose.local-gpu.yml
mkdir -p $S
case $M in
  rocm) cat > $F <<'EOF'
# Written by gpu-override.sh: AMD (ROCm)
services:
  ollama:
    image: ollama/ollama:rocm
    devices: [ /dev/kfd, /dev/dri ]
    group_add: [ video, render ]
EOF
  ;;
  vulkan)
    { echo "# Written by gpu-override.sh: Vulkan, every vendor's card together"
      echo "services:"; echo "  ollama:"; echo "    devices: [ /dev/dri ]"; echo "    group_add: [ video, render ]"
      echo "    environment: { OLLAMA_VULKAN: \"1\", NVIDIA_DRIVER_CAPABILITIES: \"compute,utility,graphics\" }"
      if [ "$HAS_NVIDIA" -gt 0 ]; then
        echo "    deploy: { resources: { reservations: { devices: [ { driver: nvidia, count: all, capabilities: [gpu, graphics, compute, utility] } ] } } }"
      fi; } > $F ;;
  *) echo "# Written by gpu-override.sh: $M (nothing extra)" > $F; echo "services: {}" >> $F ;;
esac
echo "$M" > /etc/jarvis/llm-backend
[ "${2:-}" = norestart ] || (cd /opt/jarvis-ai && python3 installer/jarvis_setup.py start)
echo "local AI backend: $M"
