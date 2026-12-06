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
  # macOS: VieNeu chạy bằng ONNX Runtime, đã tối ưu sẵn cho Apple Silicon, không cần PyTorch.
  uv sync --python 3.12
fi

echo "Tải model VieNeu-TTS (khoảng 600 MB, chỉ tải một lần)..."
uv run python -c "from vieneu import Vieneu; Vieneu().infer('Xin chào.'); print('Model OK')"

chmod +x scripts/run.sh
echo
echo "Xong! Chạy Voice Studio bằng:  ./scripts/run.sh"
