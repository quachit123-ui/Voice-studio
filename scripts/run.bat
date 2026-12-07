@echo off
rem Voice Studio - chay tren Windows. Nhap dup file nay, hoac chay trong terminal.
rem Mo cho may khac (Tailscale/LAN):  scripts\run.bat --lan --password matkhau
cd /d "%~dp0.."
set HF_HUB_OFFLINE=1
rem Right after installing, this window may not see uv on PATH yet: fall back to where uv installs itself.
set "UV=uv"
where uv >nul 2>nul || set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not exist ".venv\Scripts\python.exe" (
  echo Chua cai dat. Hay nhap dup WINDOWS-1-CAI-DAT.bat truoc.
  pause
  exit /b 1
)
start "" /min cmd /c "timeout /t 5 >nul & start http://127.0.0.1:7861"
"%UV%" run --no-sync voice-studio %*
if errorlevel 1 (
  echo.
  echo Neu loi "model not found", hay chay lai WINDOWS-1-CAI-DAT.bat khi co mang.
  pause
)
