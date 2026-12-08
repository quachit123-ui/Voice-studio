@echo off
rem Voice Studio - mo phan mem trong cua so rieng (khong can trinh duyet, khong co cua so den).
rem Muon mo bang trinh duyet hoac cho may khac truy cap: chay scripts\run.bat (xem HUONG-DAN-CAI-DAT.txt).
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Chua cai dat. Hay nhap dup WINDOWS-1-CAI-DAT.bat truoc.
  pause
  exit /b 1
)
rem Ban cai cu chua co thu vien cua so: mo bang trinh duyet nhu truoc.
if not exist ".venv\Lib\site-packages\webview" (
  call "%~dp0scripts\run.bat" %*
  exit /b
)
set HF_HUB_OFFLINE=1
start "" ".venv\Scripts\pythonw.exe" -m voice_studio.desktop
