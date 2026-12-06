@echo off
rem Voice Studio - train giong (can GPU NVIDIA). Vi du:
rem   scripts\train_voice.bat --name "Giong cua toi" --dataset data\dataset
rem Them --epochs 4 hoac --r 32 neu giong chua giong. Xem them: uv run voice-studio-train --help
cd /d "%~dp0.."
uv run --no-sync voice-studio-train %*
pause
