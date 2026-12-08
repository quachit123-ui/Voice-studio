#!/usr/bin/env bash
# Voice Studio - cài đặt trên macOS (Apple Silicon) và Linux.
# Nhấp đúp MAC-1-CAI-DAT.command (Mac), hoặc chạy trong thư mục voice-studio:  bash scripts/install.sh
set -euo pipefail
cd "$(dirname "$0")/.."

fail() { echo; echo "LỖI: $*" >&2; exit 1; }
trap 'echo; echo "LỖI: bước trên thất bại (dòng $LINENO). Kiểm tra mạng Internet rồi chạy lại." >&2' ERR

echo "== Voice Studio: cài đặt =="
echo "Thư mục: $(pwd)"

if [[ "$(uname)" == "Darwin" && "$(uname -m)" != "arm64" ]]; then
  fail "Mac chip Intel không được hỗ trợ (PyTorch không còn bản cho Mac Intel). Cần Mac chip Apple M1/M2/M3/M4."
fi

free_gb=$(df -Pk . | awk 'NR==2 {print int($4 / 1048576)}')
if [[ "${free_gb:-0}" -lt 15 ]]; then
  fail "Ổ đĩa chỉ còn ${free_gb} GB trống. Cần khoảng 15 GB (thư viện + model)."
fi

# A shell opened by double-clicking a .command file may not have uv's folder on PATH yet.
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
  echo "Cài uv (trình quản lý Python)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  command -v uv >/dev/null 2>&1 || fail "Đã cài uv nhưng không tìm thấy lệnh uv."
fi

if [[ "$(uname)" == "Linux" ]] && command -v nvidia-smi >/dev/null 2>&1; then
  echo "Tìm thấy GPU NVIDIA: $(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"
  uv sync --python 3.12 --extra cuda
else
  # macOS: VieNeu chạy bằng ONNX Runtime (tối ưu sẵn cho Apple Silicon); Qwen3, Whisper
  # và giọng đã train dùng PyTorch trên CPU.
  echo "Cài thư viện (Python 3.12 + PyTorch, tải khoảng 2 GB)..."
  uv sync --python 3.12
fi

echo "Tải model: VieNeu (tiếng Việt), Qwen3-TTS (tiếng Anh), Whisper (nhận dạng chữ)... khoảng 7 GB"
uv run --no-sync python -m voice_studio.setup_models

chmod +x scripts/run.sh scripts/make_mac_app.sh 2>/dev/null || true
chmod +x MAC-2-CHAY.command MAC-1-CAI-DAT.command 2>/dev/null || true
if [[ "$(uname)" == "Darwin" ]]; then
  bash scripts/make_mac_app.sh
fi
echo
if [[ "$(uname)" == "Darwin" ]]; then
  echo "Xong! Mở Voice Studio bằng cách nhấp đúp \"Voice Studio\" (biểu tượng chấm đỏ) trong thư mục này."
  echo "Mẹo: kéo biểu tượng đó xuống Dock để lần sau mở cho nhanh."
else
  echo "Xong! Chạy Voice Studio bằng:  ./scripts/run.sh"
fi
