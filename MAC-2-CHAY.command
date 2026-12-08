#!/usr/bin/env bash
# Voice Studio - mở phần mềm trên Mac.
# Có app "Voice Studio" (tạo lúc cài): mở cửa sổ riêng, không cần Terminal.
# Chưa có (bản cài cũ): mở bằng trình duyệt như trước; giữ cửa sổ Terminal mở trong lúc dùng.
cd "$(dirname "$0")" || exit 1
if [ -d "Voice Studio.app" ] && [ -x .venv/bin/python ] && .venv/bin/python -c "import webview" >/dev/null 2>&1; then
  open "Voice Studio.app"
  exit 0
fi
exec bash scripts/run.sh "$@"
