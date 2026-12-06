# Voice Studio - cai dat tren Windows
# Chay trong PowerShell tai thu muc voice-studio:
#   powershell -ExecutionPolicy Bypass -File scripts\install.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

Write-Host "== Voice Studio: cai dat ==" -ForegroundColor Cyan

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Cai uv (trinh quan ly Python)..."
    powershell -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

$gpu = $false
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $name = (& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1)
    if ($name) { $gpu = $true; Write-Host "Tim thay GPU NVIDIA: $name" -ForegroundColor Green }
}

if ($gpu) {
    Write-Host "Cai ban GPU (PyTorch CUDA, tai khoang 3 GB)..."
    if (Test-Path "tools\VieNeu-TTS\finetune") {
        uv sync --python 3.12 --extra cuda --extra finetune  # giu lai cong cu train da cai
    } else {
        uv sync --python 3.12 --extra cuda
    }
} else {
    Write-Host "Khong thay GPU NVIDIA, cai ban CPU..."
    uv sync --python 3.12
}

Write-Host "Tai model: VieNeu (tieng Viet), Qwen3-TTS (tieng Anh), Whisper (nhan dang chu)..."
uv run --no-sync python -m voice_studio.setup_models

if ($gpu) {
    uv run --no-sync python -c "import torch; print('CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"
}

Write-Host ""
Write-Host "Xong! Chay Voice Studio bang:  scripts\run.bat" -ForegroundColor Green
