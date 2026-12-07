@echo off
rem Voice Studio - cai dat lan dau (can Internet, tai khoang 10 GB). Nhap dup file nay.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install.ps1"
echo.
pause
