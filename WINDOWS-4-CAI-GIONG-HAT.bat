@echo off
rem Voice Studio - cai them RVC cho "Giong hat rieng" (hat bang giong cua ban). Can card NVIDIA, tai khoang 6 GB.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-singer.ps1"
pause
