#!/bin/bash
# Installs drivers/runtimes for every vendor found by detect.sh. Everything comes from Ubuntu's own archive
# (signed kernel modules, so Secure Boot keeps working), except the NVIDIA Container Toolkit (NVIDIA's apt repo).
#   NVIDIA : nvidia-driver-open (Ubuntu's recommended open kernel module) + container toolkit
#   AMD    : in-kernel amdgpu + ROCm runtime when Ubuntu ships it, Vulkan (RADV) always
#   Intel  : in-kernel xe/i915 + Level Zero / OpenCL compute + Vulkan (ANV)
#   mixed  : all of the above, plus Vulkan for every card, so one llama.cpp/Ollama backend can use them together
set -uo pipefail
. /opt/jarvis-installer/lib.sh
. "$ETC/gpu.env"
[ -f "$D/payload/gpu-pins.env" ] && . "$D/payload/gpu-pins.env"
[ "$GPU_PROFILE" = cpu ] && { echo "no AI-capable GPU: CPU only"; exit 0; }
apt_some mesa-vulkan-drivers vulkan-tools libvulkan1 pciutils clinfo

if [ "$HAS_NVIDIA" -gt 0 ]; then
  # under Windows (WSL2) the Windows NVIDIA driver is the driver: never install a Linux one there
  if [ "${IN_WSL:-0}" = 0 ] && ! command -v nvidia-smi >/dev/null || ! nvidia-smi >/dev/null 2>&1; then
    apt_some ubuntu-drivers-common
    # the personal edition pins the owner's current driver branch (written by collect.sh)
    if [ -n "${NVIDIA_PKG:-}" ]; then apt_q install "$NVIDIA_PKG" || ubuntu-drivers install --gpgpu
    else ubuntu-drivers install --gpgpu || apt_some nvidia-driver-open; fi
    apt_some nvidia-utils-server nvidia-utils nvidia-headless-no-dkms-open
    touch "$ETC/reboot-needed"
  fi
  if ! command -v nvidia-ctk >/dev/null; then
    apt_some nvidia-container-toolkit
    if ! command -v nvidia-ctk >/dev/null; then
      curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit.gpg
      curl -fsSL https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
        | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit.gpg] https://#' \
        > /etc/apt/sources.list.d/nvidia-container-toolkit.list
      apt_q update && apt_q install nvidia-container-toolkit
    fi
  fi
fi

if [ "$HAS_AMD" -gt 0 ]; then
  # amdgpu is in the kernel. ROCm userspace: Ubuntu 26.04 ships it in the archive; Ollama also brings its own ROCm libs.
  apt_some rocm-smi rocminfo rocm-core libamdhip64-6 libamdhip64-5 radeontop
  echo 'KERNEL=="kfd", GROUP="render", MODE="0660"' > /etc/udev/rules.d/70-jarvis-kfd.rules
fi

if [ "$HAS_INTEL" -gt 0 ]; then
  apt_some intel-opencl-icd libze1 libze-intel-gpu1 intel-level-zero-gpu intel-media-va-driver-non-free intel-gpu-tools
fi

for g in render video; do getent group $g >/dev/null && usermod -aG $g "$OWNER_USER"; done
echo "drivers done for $GPU_PROFILE"
exit 0
