#!/usr/bin/env bash
# Builds "Voice Studio.app" in the install folder (macOS). Run by scripts/install.sh; safe to run again.
# The app is made here, on the Mac, so macOS does not quarantine it: it opens with a double-click.
# It remembers this install folder, so it can be dragged to the Dock or to Applications.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
APP="$ROOT/Voice Studio.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp voice_studio/assets/icon.icns "$APP/Contents/Resources/icon.icns"

cat > "$APP/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Voice Studio</string>
  <key>CFBundleDisplayName</key><string>Voice Studio</string>
  <key>CFBundleIdentifier</key><string>local.voicestudio.app</string>
  <key>CFBundleExecutable</key><string>VoiceStudio</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>0.1.0</string>
  <key>CFBundleVersion</key><string>1</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Voice Studio thu giọng của bạn để clone và train giọng.</string>
</dict>
</plist>
PLIST

{
  echo '#!/bin/bash'
  echo '# Voice Studio: opens the app window. Made by scripts/make_mac_app.sh.'
  printf 'ROOT=%q\n' "$ROOT"
  cat <<'LAUNCH'
cd "$ROOT" 2>/dev/null || {
  osascript -e 'display alert "Không tìm thấy thư mục Voice Studio" message "Thư mục cài đã bị đổi chỗ hoặc đổi tên. Nhấp đúp MAC-1-CAI-DAT.command trong thư mục mới để tạo lại app."' >/dev/null
  exit 1
}
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c "import webview" >/dev/null 2>&1; then
  osascript -e 'display alert "Voice Studio chưa cài xong" message "Nhấp đúp MAC-1-CAI-DAT.command trong thư mục Voice Studio, chờ chữ Xong! rồi mở lại app."' >/dev/null
  exit 1
fi
mkdir -p data
export HF_HUB_OFFLINE=1
exec .venv/bin/python -m voice_studio.desktop >> data/app.log 2>&1
LAUNCH
} > "$APP/Contents/MacOS/VoiceStudio"
chmod +x "$APP/Contents/MacOS/VoiceStudio"
touch "$APP"  # make Finder pick up the icon
echo "Đã tạo app: $APP"
