@echo off
rem Voice Studio - chay tren Windows. Nhap dup file nay, hoac chay trong terminal.
rem Mo cho may khac (Tailscale/LAN):  scripts\run.bat --lan --password matkhau
cd /d "%~dp0.."
set HF_HUB_OFFLINE=1
start "" /min cmd /c "timeout /t 5 >nul & start http://127.0.0.1:7861"
uv run --no-sync voice-studio %*
if errorlevel 1 (
  echo.
  echo Neu loi "model not found", hay chay lai scripts\install.ps1 khi co mang.
  pause
)
