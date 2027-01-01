#!/bin/sh
# SPDX-License-Identifier: Apache-2.0
#
# core-hardware (docs/adr/0158 §6): what this machine has, as KEY=VALUE
# lines, read on the host because a container sees only its engine's share.
# It only reads; core/local_model.py judges. A figure this host does not
# give has no line.
set -u
put() { [ -z "$2" ] || printf '%s=%s\n' "$1" "$2"; }
most() { grep -E '^[0-9]+$' | sort -rn | head -n 1; }  # nvidia-smi without its driver prints words

os=$(uname -s)
arch=$(uname -m)
put OS "$os"
if [ "$os" = Darwin ]; then
  # A shell under Rosetta says x86_64 on Apple silicon; the kernel does not.
  [ "$(sysctl -n hw.optional.arm64 2>/dev/null)" != 1 ] || arch=arm64
  put RAM_BYTES "$(sysctl -n hw.memsize 2>/dev/null)"
else
  put RAM_BYTES "$(awk '/^MemTotal:/ { printf "%.0f", $2 * 1024 }' /proc/meminfo 2>/dev/null)"
fi
put ARCH "$arch"
# The largest single GPU: NVIDIA's own tool, then the amdgpu driver's files.
put NVIDIA_MIB "$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | most)"
put AMD_BYTES "$(cat "${DRM_DIR:-/sys/class/drm}"/card*/device/mem_info_vram_total 2>/dev/null | most)"
# What the container engine holds: on a Mac, its virtual machine.
engine=${CONTAINER_ENGINE:-podman}
put ENGINE_BYTES "$("$engine" info --format '{{.Host.MemTotal}}' 2>/dev/null || "$engine" info --format '{{.MemTotal}}' 2>/dev/null)"
