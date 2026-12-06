#!/usr/bin/env bash
# Voice Studio - cài đặt trên macOS (Apple Silicon) và Linux.
# Chạy trong thư mục voice-studio:  bash scripts/install.sh
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== Voice Studio: cài đặt =="

if ! command -v uv >/dev/null 2>&1; then
  echo "Cài uv (trình quản lý Python)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

if [[ "$(uname)" == "Linux" ]] && command -v nvidia-smi >/dev/null 2>&1; then
  echo "Tìm thấy GPU NVIDIA: $(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"
  uv sync --python 3.12 --extra cuda
else
  # macOS: VieNeu chạy bằng ONNX Runtime (tối ưu sẵn cho Apple Silicon); Qwen3, Whisper
  # và giọng đã train dùng PyTorch trên CPU.
  uv sync --python 3.12
fi

echo "Tải model: VieNeu (tiếng Việt), Qwen3-TTS (tiếng Anh), Whisper (nhận dạng chữ)..."
uv run --no-sync python -m voice_studio.setup_models

chmod +x scripts/run.sh
echo
echo "Xong! Chạy Voice Studio bằng:  ./scripts/run.sh"
