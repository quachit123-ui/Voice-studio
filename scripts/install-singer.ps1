# Voice Studio - cai them RVC (Applio) cho "Giong hat rieng" o trang Lam bai hat (Windows, card NVIDIA)
# Nhap dup WINDOWS-4-CAI-GIONG-HAT.bat o thu muc goc (sau WINDOWS-1 va WINDOWS-3).
# RVC duoc cai vao thu muc "rvc" nam canh thu muc Voice Studio, co thu vien rieng.
# Tai khoang 6 GB, sau khi cai chiem khoang 10 GB.
# (File nay de khong dau: PowerShell 5.1 doc file .ps1 khong BOM theo bang ma ANSI.)
$ErrorActionPreference = "Continue"
$app = Split-Path $PSScriptRoot -Parent
$dest = Join-Path (Split-Path $app -Parent) "rvc"
if ($env:VS_RVC_DIR) { $dest = $env:VS_RVC_DIR }
# The Applio version Voice Studio was tested with (rvc_tool.py calls its core.py functions).
$commit = "804d930565bce5ef1399a4a9b460fb1f7504fc17"

function Fail($msg) {
    Write-Host ""
    Write-Host "LOI: $msg" -ForegroundColor Red
    Write-Host "Chua cai xong. Sua loi tren roi chay lai WINDOWS-4-CAI-GIONG-HAT.bat (phan da tai se khong tai lai)." -ForegroundColor Red
    exit 1
}
function Step($what) {
    if ($LASTEXITCODE -ne 0) { Fail "$what that bai (ma loi $LASTEXITCODE). Kiem tra mang Internet." }
}

Write-Host "== Voice Studio: cai RVC (Giong hat rieng) ==" -ForegroundColor Cyan
Write-Host "Cai vao: $dest"

if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    Fail "Khong thay card NVIDIA. Hoc giong hat can card NVIDIA (toi thieu 6 GB)."
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { $env:Path = "$env:USERPROFILE\.local\bin;$env:Path" }
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { Fail "Chua co uv. Hay cai Voice Studio truoc (WINDOWS-1-CAI-DAT.bat)." }

$parent = Split-Path $dest -Parent
$drive = (Get-Item $parent).PSDrive
if ($drive.Free -and $drive.Free -lt 15GB) {
    Fail ("O {0}: chi con {1:N1} GB trong. Can khoang 15 GB." -f $drive.Name, ($drive.Free / 1GB))
}

# 1. Source code (a zip of the tested version, no git needed).
if (-not (Test-Path (Join-Path $dest "core.py"))) {
    Write-Host "Tai ma nguon Applio (RVC)..."
    $zip = Join-Path $env:TEMP "applio-$commit.zip"
    $tmp = Join-Path $env:TEMP "applio-$commit"
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest "https://codeload.github.com/IAHispano/Applio/zip/$commit" -OutFile $zip -UseBasicParsing
        if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
        Expand-Archive $zip -DestinationPath $tmp -Force
    } catch { Fail "Khong tai duoc ma nguon Applio: $_" }
    $inner = Get-ChildItem $tmp -Directory | Select-Object -First 1
    New-Item -ItemType Directory -Force $dest | Out-Null
    Get-ChildItem $inner.FullName -Force | Move-Item -Destination $dest -Force
    Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
} else {
    Write-Host "Da co ma nguon Applio, bo qua buoc tai."
}

# 2. Its own libraries (PyTorch CUDA 12.8 etc.) + the vocal separator. No Gradio: Voice Studio is the interface.
Set-Location $dest
$py = Join-Path $dest ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    uv venv --python 3.12 .venv
    Step "Tao moi truong Python cho RVC"
}
Write-Host "Cai thu vien cho RVC (khoang 4 GB)..."
uv pip install --python $py -r requirements-engine.txt audio-separator --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match
Step "Cai thu vien RVC"

# 3. Base models (pretrained voice, pitch and content models, about 2 GB) and the vocal separation model.
Write-Host "Tai mo hinh nen (khoang 2 GB)..."
& $py -c "import core; core.run_prerequisites_script(pretraineds_hifigan=True, models=True, exe=True); core.pretrained_selector('HiFi-GAN', 40000); print('ok')"
Step "Tai mo hinh nen RVC"
& $py -c "from audio_separator.separator import Separator; s = Separator(model_file_dir=r'$dest\rvc\models\uvr', log_level=30); s.load_model(model_filename='UVR-MDX-NET-Voc_FT.onnx'); print('ok')"
Step "Tai mo hinh tach giong"

& $py -c "import torch; assert torch.cuda.is_available(); print('CUDA:', torch.cuda.get_device_name(0))"
Step "Kiem tra card NVIDIA cho RVC"

Write-Host ""
Write-Host "Xong! Mo Voice Studio, vao trang 'Lam bai hat', khung 'Giong hat rieng'." -ForegroundColor Green
