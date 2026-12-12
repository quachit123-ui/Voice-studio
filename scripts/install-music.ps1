# Voice Studio - cai them ACE-Step 1.5 cho trang "Lam bai hat" (Windows, card NVIDIA)
# Nhap dup WINDOWS-3-CAI-LAM-BAI-HAT.bat o thu muc goc (sau khi da cai Voice Studio bang WINDOWS-1-CAI-DAT.bat).
# ACE-Step duoc cai vao thu muc "ace-step" nam canh thu muc Voice Studio, co thu vien rieng
# (phien ban PyTorch/transformers cua no khac Voice Studio). Tai khoang 10 GB, can khoang 15 GB trong.
# (File nay de khong dau: PowerShell 5.1 doc file .ps1 khong BOM theo bang ma ANSI.)
$ErrorActionPreference = "Continue"
$app = Split-Path $PSScriptRoot -Parent
$dest = Join-Path (Split-Path $app -Parent) "ace-step"
if ($env:VS_ACESTEP_DIR) { $dest = $env:VS_ACESTEP_DIR }
# The ACE-Step version Voice Studio was tested with (music_worker.py uses its Python API).
$commit = "ca1e85fe9430179831e6bc6be790c332190a3866"

function Fail($msg) {
    Write-Host ""
    Write-Host "LOI: $msg" -ForegroundColor Red
    Write-Host "Chua cai xong. Sua loi tren roi chay lai WINDOWS-3-CAI-LAM-BAI-HAT.bat (phan da tai se khong tai lai)." -ForegroundColor Red
    exit 1
}
function Step($what) {
    if ($LASTEXITCODE -ne 0) { Fail "$what that bai (ma loi $LASTEXITCODE). Kiem tra mang Internet." }
}

Write-Host "== Voice Studio: cai ACE-Step 1.5 (Lam bai hat) ==" -ForegroundColor Cyan
Write-Host "Cai vao: $dest"

if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    Fail "Khong thay card NVIDIA. ACE-Step tren Windows can card NVIDIA (toi thieu 4-6 GB)."
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { $env:Path = "$env:USERPROFILE\.local\bin;$env:Path" }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { Fail "Chua co uv. Hay cai Voice Studio truoc (WINDOWS-1-CAI-DAT.bat)." }

$parent = Split-Path $dest -Parent
$drive = (Get-Item $parent).PSDrive
if ($drive.Free -and $drive.Free -lt 15GB) {
    Fail ("O {0}: chi con {1:N1} GB trong. Can khoang 15 GB." -f $drive.Name, ($drive.Free / 1GB))
}

# 1. Source code: a zip of the tested version from GitHub (no git needed).
if (-not (Test-Path (Join-Path $dest "pyproject.toml"))) {
    Write-Host "Tai ma nguon ACE-Step..."
    $zip = Join-Path $env:TEMP "ace-step-$commit.zip"
    $tmp = Join-Path $env:TEMP "ace-step-$commit"
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest "https://codeload.github.com/ace-step/ACE-Step-1.5/zip/$commit" -OutFile $zip -UseBasicParsing
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-Archive $zip -DestinationPath $tmp -Force
    } catch { Fail "Khong tai duoc ma nguon ACE-Step: $_" }
    $inner = Get-ChildItem $tmp -Directory | Select-Object -First 1
    New-Item -ItemType Directory -Force $dest | Out-Null
    Get-ChildItem $inner.FullName -Force | Move-Item -Destination $dest -Force
    Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
} else {
    Write-Host "Da co ma nguon ACE-Step, bo qua buoc tai."
}

# 2. Its own libraries (PyTorch CUDA 12.8 etc.), about 3 GB.
Set-Location $dest
Write-Host "Cai thu vien cho ACE-Step (khoang 3 GB)..."
uv sync --python 3.12
Step "Cai thu vien ACE-Step"

# 3. Models: DiT turbo + VAE + text encoder (~6 GB) and the small language model (~1.3 GB).
#    The 1.7B language model in the main repo is skipped: 6 GB cards cannot use it.
Write-Host "Tai model ACE-Step (khoang 7 GB)..."
$py = @"
from huggingface_hub import snapshot_download
snapshot_download('ACE-Step/Ace-Step1.5', local_dir=r'$dest\checkpoints', ignore_patterns=['acestep-5Hz-lm-1.7B/*'])
snapshot_download('ACE-Step/acestep-5Hz-lm-0.6B', local_dir=r'$dest\checkpoints\acestep-5Hz-lm-0.6B')
print('ok')
"@
uv run --no-sync python -c $py
Step "Tai model ACE-Step"

uv run --no-sync python -c "import torch; assert torch.cuda.is_available(); print('CUDA:', torch.cuda.get_device_name(0))"
Step "Kiem tra card NVIDIA cho ACE-Step"

Write-Host ""
Write-Host "Xong! Mo Voice Studio (WINDOWS-2-CHAY.bat), chon trang 'Lam bai hat'." -ForegroundColor Green
