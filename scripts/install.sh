#!/usr/bin/env bash
# Voice Studio - cài đặt trên macOS (Apple Silicon) và Linux.
# Chạy trong thư mục voice-studio:  bash scripts/install.sh
# Thêm --trained để dùng được giọng đã train (cài PyTorch, khoảng 1 GB):  bash scripts/install.sh --trained
set -euo pipefail
cd "$(dirname "$0")/.."
TRAINED=0
[[ "${1:-}" == "--trained" ]] && TRAINED=1

echo "== Voice Studio: cài đặt =="

if ! command -v uv >/dev/null 2>&1; then
  echo "Cài uv (trình quản lý Python)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

if [[ "$(uname)" == "Linux" ]] && command -v nvidia-smi >/dev/null 2>&1; then
  echo "Tìm thấy GPU NVIDIA: $(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"
  uv sync --python 3.12 --extra cuda
  TRAINED=1  # bản CUDA đã có PyTorch
elif [[ $TRAINED == 1 ]]; then
  # Giọng đã train chạy bằng PyTorch trên CPU (model đã merge không có bản ONNX).
  uv sync --python 3.12 --extra trained
else
  # macOS: VieNeu chạy bằng ONNX Runtime, đã tối ưu sẵn cho Apple Silicon, không cần PyTorch.
  uv sync --python 3.12
fi

echo "Tải model VieNeu-TTS (khoảng 600 MB, chỉ tải một lần)..."
uv run --no-sync python -c "from vieneu import Vieneu; Vieneu().infer('Xin chào.'); print('Model OK')"
if [[ $TRAINED == 1 ]]; then
  echo "Tải phần PyTorch của model để dùng giọng đã train khi offline..."
  uv run --no-sync python -c "from vieneu import Vieneu; Vieneu(backend='pytorch', device='cpu').infer('Xin chào.'); print('PyTorch OK')"
fi

chmod +x scripts/run.sh
echo
echo "Xong! Chạy Voice Studio bằng:  ./scripts/run.sh"
