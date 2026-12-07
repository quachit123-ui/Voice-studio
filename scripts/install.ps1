# Voice Studio - cai dat tren Windows
# Nhap dup WINDOWS-1-CAI-DAT.bat o thu muc goc, hoac chay trong PowerShell tai thu muc voice-studio:
#   powershell -ExecutionPolicy Bypass -File scripts\install.ps1
# (File nay de khong dau: PowerShell 5.1 doc file .ps1 khong BOM theo bang ma ANSI.)
# "Continue", not "Stop": in PowerShell 5.1 a program writing to stderr (uv's progress, Python warnings)
# under 2>$null would abort the script. Every step checks its exit code instead (Step below).
$ErrorActionPreference = "Continue"
Set-Location (Split-Path $PSScriptRoot -Parent)

function Fail($msg) {
    Write-Host ""
    Write-Host "LOI: $msg" -ForegroundColor Red
    Write-Host "Cai dat chua xong. Sua loi tren roi chay lai WINDOWS-1-CAI-DAT.bat (cac phan da tai se khong tai lai)." -ForegroundColor Red
    exit 1
}

# A native program failing does not stop PowerShell 5.1: check every step's exit code.
function Step($what) {
    if ($LASTEXITCODE -ne 0) { Fail "$what that bai (ma loi $LASTEXITCODE). Kiem tra mang Internet." }
}

Write-Host "== Voice Studio: cai dat ==" -ForegroundColor Cyan
Write-Host "Thu muc: $(Get-Location)"

$drive = (Get-Item .).PSDrive
if ($drive.Free -and $drive.Free -lt 15GB) {
    Fail ("O {0}: chi con {1:N1} GB trong. Can khoang 15 GB (thu vien + model)." -f $drive.Name, ($drive.Free / 1GB))
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Cai uv (trinh quan ly Python)..."
    powershell -NoProfile -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"
    Step "Cai uv"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { Fail "Da cai uv nhung khong tim thay uv.exe." }
}

$gpu = $false
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $name = (& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1)
    if ($name) { $gpu = $true; Write-Host "Tim thay GPU NVIDIA: $name" -ForegroundColor Green }
}

if ($gpu) {
    Write-Host "Cai ban GPU (Python 3.12 + PyTorch CUDA, tai khoang 3 GB)..."
    if (Test-Path "tools\VieNeu-TTS\finetune") {
        uv sync --python 3.12 --extra cuda --extra finetune  # giu lai cong cu train da cai
    } else {
        uv sync --python 3.12 --extra cuda
    }
} else {
    Write-Host "Khong thay GPU NVIDIA, cai ban CPU (chay duoc nhung cham)..." -ForegroundColor Yellow
    uv sync --python 3.12
}
Step "Cai thu vien Python"

Write-Host "Tai model: VieNeu (tieng Viet), Qwen3-TTS (tieng Anh), Whisper (nhan dang chu)... khoang 7 GB"
uv run --no-sync python -m voice_studio.setup_models
Step "Tai model"

if ($gpu) {
    $cuda = (uv run --no-sync python -c "import torch; print(torch.cuda.is_available())" 2>$null | Select-Object -Last 1)
    if ("$cuda".Trim() -eq "True") {
        Write-Host "GPU san sang (CUDA)." -ForegroundColor Green
    } else {
        Write-Host "Canh bao: co GPU NVIDIA nhung PyTorch khong dung duoc CUDA. App se chay bang CPU (cham)." -ForegroundColor Yellow
        Write-Host "Thu cap nhat driver NVIDIA moi nhat roi chay lai WINDOWS-1-CAI-DAT.bat." -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "Xong! Mo Voice Studio bang cach nhap dup WINDOWS-2-CHAY.bat" -ForegroundColor Green
