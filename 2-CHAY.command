#!/usr/bin/env bash
# Voice Studio - mở phần mềm trên Mac. Nhấp đúp file này, trình duyệt sẽ tự mở http://127.0.0.1:7861
# Giữ cửa sổ Terminal mở trong lúc dùng; đóng nó là tắt phần mềm.
cd "$(dirname "$0")" || exit 1
exec bash scripts/run.sh "$@"
