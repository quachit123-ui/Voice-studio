#!/usr/bin/env bash
# Voice Studio - chạy trên macOS / Linux. Trên Mac: nhấp đúp MAC-2-CHAY.command.
# Mở cho máy khác (Tailscale/LAN):  ./scripts/run.sh --lan --password matkhau
cd "$(dirname "$0")/.."
export HF_HUB_OFFLINE=1
# A shell opened by double-clicking a .command file may not have uv's folder on PATH.
export PATH="$HOME/.local/bin:$PATH"
if [[ ! -x .venv/bin/python ]]; then
  echo "Chưa cài đặt. Hãy nhấp đúp MAC-1-CAI-DAT.command (hoặc chạy: bash scripts/install.sh) trước."
  read -n 1 -s -r -p "Bấm phím bất kỳ để đóng..." || true
  exit 1
fi
# Open the browser only once the server answers (loading the models can take a minute on a Mac).
( for _ in $(seq 600); do curl -fs -o /dev/null http://127.0.0.1:7861/ && break; sleep 0.5; done
  (command -v open >/dev/null && open "http://127.0.0.1:7861") || (command -v xdg-open >/dev/null && xdg-open "http://127.0.0.1:7861") ) >/dev/null 2>&1 &
exec uv run --no-sync voice-studio "$@"
