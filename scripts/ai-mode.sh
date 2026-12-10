#!/usr/bin/env bash
set -euo pipefail
case "${AI_BACKEND:-cpu}" in
 cpu) echo 'CPU fallback selected; install llama.cpp or ONNX Runtime to serve models.';;
 cuda) command -v nvidia-smi >/dev/null && nvidia-smi || { echo 'CUDA runtime unavailable' >&2; exit 3; };;
 rocm) command -v rocm-smi >/dev/null && rocm-smi || { echo 'ROCm runtime unavailable' >&2; exit 3; };;
 vulkan) command -v vulkaninfo >/dev/null && vulkaninfo --summary || { echo 'Vulkan runtime unavailable' >&2; exit 3; };;
 *) echo 'Backend must be cpu/cuda/rocm/vulkan' >&2; exit 2;;
esac
