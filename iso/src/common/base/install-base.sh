#!/bin/bash
# Docker Engine + Compose from Ubuntu's archive, the GPU hook for containers, and the jarvis-gpu helper.
set -uo pipefail
. /opt/jarvis-installer/lib.sh
. "$ETC/gpu.env"
command -v docker >/dev/null || apt_q install docker.io docker-compose-v2 || apt_q install docker.io docker-compose-plugin
systemctl enable --now docker
usermod -aG docker "$OWNER_USER"
if [ "$HAS_NVIDIA" -gt 0 ] && command -v nvidia-ctk >/dev/null; then
  nvidia-ctk runtime configure --runtime=docker && systemctl restart docker
fi
install -m 755 "$D/gpu/jarvis-gpu" /usr/local/bin/jarvis-gpu
install -m 755 "$D/gpu/jarvis-gpu-unlock" /usr/local/bin/jarvis-gpu-unlock
docker compose version
