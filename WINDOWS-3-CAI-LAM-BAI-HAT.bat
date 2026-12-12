@echo off
rem Voice Studio - cai them ACE-Step 1.5 cho trang "Lam bai hat" (can card NVIDIA, tai khoang 10 GB).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-music.ps1"
pause
