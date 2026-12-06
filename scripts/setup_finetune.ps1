# Voice Studio - cai cong cu train giong (chi may co GPU NVIDIA)
# Chay trong PowerShell tai thu muc voice-studio:
#   powershell -ExecutionPolicy Bypass -File scripts\setup_finetune.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)

if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    Write-Host "Khong tim thay GPU NVIDIA. Train giong can GPU NVIDIA." -ForegroundColor Red
    exit 1
}
Write-Host "GPU: $(& nvidia-smi --query-gpu=name,memory.total --format=csv,noheader)" -ForegroundColor Green

Write-Host "Cai PyTorch CUDA + thu vien train (peft, accelerate)..."
uv sync --python 3.12 --extra cuda --extra finetune

uv run --no-sync python -c "import torch, peft; print('CUDA:', torch.cuda.is_available(), '| peft', peft.__version__)"
uv run --no-sync python -c "from voice_studio.train import ensure_tools; ensure_tools(); print('Cong cu fine-tune: OK')"

Write-Host ""
Write-Host "Xong! Khi da co du lieu, train bang:" -ForegroundColor Green
Write-Host '  scripts\train_voice.bat --name "Giong cua toi" --dataset data\dataset'
