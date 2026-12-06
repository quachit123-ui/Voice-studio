#!/usr/bin/env bash
# Voice Studio - chạy trên macOS / Linux.
# Mở cho máy khác (Tailscale/LAN):  ./scripts/run.sh --lan --password matkhau
cd "$(dirname "$0")/.."
export HF_HUB_OFFLINE=1
( sleep 3; (command -v open >/dev/null && open "http://127.0.0.1:7861") || (command -v xdg-open >/dev/null && xdg-open "http://127.0.0.1:7861") ) >/dev/null 2>&1 &
exec uv run --no-sync voice-studio "$@"
