# Richtet den SwissUI Bild-Server auf einem Windows-PC mit NVIDIA-Grafikkarte ein.
# Mehrfach ausfuehrbar: was schon da ist, wird uebersprungen.
#
#   powershell -ExecutionPolicy Bypass -File image-server\install.ps1
#   powershell -ExecutionPolicy Bypass -File image-server\install.ps1 -InstallDir D:\SwissUI-Image -Models klein -Autostart -Firewall
#
# Optional und freiwillig: Jede Person installiert den Bild-Server selbst auf ihrem eigenen PC.
# Voraussetzungen: Windows 10/11, NVIDIA-Grafikkarte mit 12 GB, 16 GB RAM, rund 30 GB frei, Internet fuer die Downloads.
#
# Modelle (alle fuer kommerzielle Nutzung erlaubt, siehe README.md):
#   klein  FLUX.2 klein 4B, Apache 2.0 (Standard, kann Stilvorlagen nutzen)
#   zimage Z-Image Turbo, Apache 2.0
#   sdxl   Stable Diffusion XL Base 1.0, OpenRAIL++-M
param(
    [string]$InstallDir = $(if ($env:SWISSUI_IMAGE_HOME) { $env:SWISSUI_IMAGE_HOME } else { "C:\SwissUI-Image" }),
    [string[]]$Models = @("klein", "zimage"),
    [int]$Port = 8790,
    [switch]$Autostart,     # optional: beim Anmelden automatisch starten
    [switch]$Firewall       # optional: Port fuer andere PCs im Heimnetz freigeben (Admin-Abfrage)
)
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
function Step($t) { Write-Host "`n== $t" -ForegroundColor Cyan }
function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User") }

Step "Grafikkarte"
$gpu = & nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null
if (-not $gpu) { throw "Keine NVIDIA-Grafikkarte oder kein Treiber gefunden (nvidia-smi). Treiber installieren und neu starten." }
$name, $mb = $gpu.Split(",") | ForEach-Object { $_.Trim() }
Write-Host "$name, $mb MB"
if ([int]$mb -lt 11000) { Write-Warning "Unter 12 GB Grafikspeicher: nur -Models zimage verwenden, Bilder dauern laenger." }

Step "Git und Python"
Refresh-Path
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    winget install --id Git.Git -e --silent --accept-package-agreements --accept-source-agreements --disable-interactivity
}
$py = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $py -or $py -like "*WindowsApps*") {
    winget install --id Python.Python.3.12 -e --silent --scope user --accept-package-agreements --accept-source-agreements --disable-interactivity
}
Refresh-Path
git --version; python --version

Step "ComfyUI und Python-Umgebung in $InstallDir"
New-Item -ItemType Directory -Force $InstallDir | Out-Null
[Environment]::SetEnvironmentVariable("SWISSUI_IMAGE_HOME", $InstallDir, "User"); $env:SWISSUI_IMAGE_HOME = $InstallDir
if (-not (Test-Path "$InstallDir\ComfyUI")) { git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git "$InstallDir\ComfyUI" }
else { git -C "$InstallDir\ComfyUI" pull --ff-only }
$vpy = "$InstallDir\venv\Scripts\python.exe"
if (-not (Test-Path $vpy)) { python -m venv "$InstallDir\venv" }
& $vpy -m pip install -q --upgrade pip
& $vpy -m pip install -q torch torchvision --index-url https://download.pytorch.org/whl/cu130
& $vpy -m pip install -q -r "$InstallDir\ComfyUI\requirements.txt" -r "$PSScriptRoot\requirements.txt"

Step "PyTorch und Grafikkarte pruefen"
function Test-Torch { & $vpy -c "import torch, onnxruntime; assert torch.cuda.is_available(); print(torch.cuda.get_device_name(0))" 2>$null; return $LASTEXITCODE -eq 0 }
if (-not (Test-Torch)) {
    # Meist fehlt die Visual C++ Runtime. Ohne Admin-Rechte: die von Microsoft signierten DLLs neben PyTorch legen.
    Write-Host "Visual C++ Runtime fehlt, lege sie benutzerlokal ab ..."
    $dl = "$InstallDir\dl\msvc"; Remove-Item -Recurse -Force $dl -ErrorAction SilentlyContinue; New-Item -ItemType Directory -Force $dl | Out-Null
    & $vpy -m pip download -q --no-deps --only-binary=:all: msvc-runtime -d $dl
    $whl = Get-ChildItem $dl -Filter *.whl | Select-Object -First 1
    Copy-Item $whl.FullName "$dl\w.zip"; Expand-Archive -Force "$dl\w.zip" "$dl\x"
    $dlls = Get-ChildItem "$dl\x" -Recurse -Filter *.dll | Where-Object { $_.DirectoryName -like "*Scripts" }
    foreach ($d in $dlls) {
        $sig = Get-AuthenticodeSignature $d.FullName
        if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notlike "*Microsoft*") { throw "$($d.Name) ist nicht von Microsoft signiert, Abbruch." }
    }
    foreach ($t in "$InstallDir\venv\Lib\site-packages\torch\lib", "$InstallDir\venv\Lib\site-packages\onnxruntime\capi", "$InstallDir\venv\Scripts") {
        $dlls | Copy-Item -Destination $t -Force
    }
    if (-not (Test-Torch)) { throw "PyTorch startet nicht. Bitte 'winget install Microsoft.VCRedist.2015+.x64' als Admin ausfuehren." }
}

Step "Modelle"
$hf = "https://huggingface.co/Comfy-Org"
$files = @{
    "upscale_models\RealESRGAN_x4plus.pth"           = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth"
    "upscale_models\RealESRGAN_x4plus_anime_6B.pth"  = "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.2.4/RealESRGAN_x4plus_anime_6B.pth"
}
if ($Models -contains "klein" -or $Models -contains "zimage") {
    $files["text_encoders\qwen_3_4b_fp8_mixed.safetensors"] = "$hf/z_image_turbo/resolve/main/split_files/text_encoders/qwen_3_4b_fp8_mixed.safetensors"
}
if ($Models -contains "klein") {
    $files["diffusion_models\flux-2-klein-4b.safetensors"] = "$hf/flux2-klein/resolve/main/split_files/diffusion_models/flux-2-klein-4b.safetensors"
    $files["vae\flux2-vae.safetensors"] = "$hf/flux2-klein/resolve/main/split_files/vae/flux2-vae.safetensors"
}
if ($Models -contains "zimage") {
    $files["diffusion_models\z_image_turbo_int8_convrot.safetensors"] = "$hf/z_image_turbo/resolve/main/split_files/diffusion_models/z_image_turbo_int8_convrot.safetensors"
    $files["vae\ae.safetensors"] = "$hf/z_image_turbo/resolve/main/split_files/vae/ae.safetensors"
}
if ($Models -contains "sdxl") {
    $files["checkpoints\sd_xl_base_1.0.safetensors"] = "https://huggingface.co/stabilityai/stable-diffusion-xl-base-1.0/resolve/main/sd_xl_base_1.0.safetensors"
}
foreach ($k in $files.Keys) {
    $dest = "$InstallDir\models\$k"
    New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
    Write-Host "- $k"
    if (Test-Path $dest) { continue }  # fertig geladen
    # erst nach .part, dann umbenennen: so gilt nur eine vollstaendige Datei als fertig; -C - setzt Abbrueche fort
    curl.exe -fsSL -C - -o "$dest.part" $files[$k]
    if ($LASTEXITCODE -ne 0) { throw "Download fehlgeschlagen: $k" }
    Move-Item "$dest.part" $dest
}
@"
swissui:
  base_path: $($InstallDir.Replace('\','/'))/models
  checkpoints: checkpoints
  diffusion_models: diffusion_models
  text_encoders: text_encoders
  vae: vae
  upscale_models: upscale_models
"@ | Set-Content -Encoding ascii "$InstallDir\extra_model_paths.yaml"

Step "Freistellen (BiRefNet) vorladen"
& $vpy -c "import torch, rembg; rembg.new_session('birefnet-general')" | Out-Null

if ($Autostart) {
    Step "Autostart beim Anmelden"
    $ws = New-Object -ComObject WScript.Shell
    $lnk = $ws.CreateShortcut("$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\SwissUI Bild-Server.lnk")
    $lnk.TargetPath = "$PSScriptRoot\start.cmd"; $lnk.WorkingDirectory = $PSScriptRoot; $lnk.WindowStyle = 7; $lnk.Save()
}

if ($Firewall) {
    Step "Firewall: Port $Port nur fuer das lokale Netz (Windows fragt nach Admin-Rechten)"
    $cmd = "Remove-NetFirewallRule -DisplayName 'SwissUI Bild-Server' -ErrorAction SilentlyContinue; " +
           "New-NetFirewallRule -DisplayName 'SwissUI Bild-Server' -Direction Inbound -Protocol TCP -LocalPort $Port -RemoteAddress LocalSubnet -Profile Any -Action Allow"
    try { Start-Process powershell -Verb RunAs -Wait -ArgumentList "-NoProfile", "-Command", $cmd }
    catch { Write-Warning "Firewall-Regel nicht gesetzt. Als Admin ausfuehren: $cmd" }
}

Step "Fertig"
$ip = (Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.PrefixOrigin -in "Dhcp", "Manual" -and $_.IPAddress -notlike "169.*" } | Select-Object -First 1).IPAddress
Write-Host "Starten: $PSScriptRoot\start.cmd$(if ($Autostart) { ' (startet kuenftig automatisch beim Anmelden)' })"
Write-Host "Auf dem Arbeits-PC setzen:"
Write-Host "  SWISSUI_IMAGE_URL   = http://${ip}:$Port"
Write-Host "  SWISSUI_IMAGE_TOKEN = Inhalt von $PSScriptRoot\token.txt (entsteht beim ersten Start)"
