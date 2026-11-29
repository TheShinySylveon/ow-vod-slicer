<#
.SYNOPSIS
  Assemble src-tauri/sidecar for dev runs and the MSI bundle.

.DESCRIPTION
  The app ships an embedded Python 3.12 runtime, the backend's pip packages,
  ffmpeg/ffprobe, and a copy of backend/ under src-tauri/sidecar:

    sidecar/
      backend/          <- copied from ./backend (always refreshed)
      python/           <- embeddable CPython 3.12 (python.exe, python312._pth, ...)
      python-packages/  <- pip install --target of backend/requirements.txt
      ffmpeg/           <- ffmpeg.exe, ffprobe.exe

  -FromInstalled copies python, python-packages and ffmpeg from an existing
  OW VOD Slicer install (the quickest way to get a working dev setup).
  Without it, the script builds them: downloads the official embeddable
  Python from python.org, pip-installs requirements, and expects ffmpeg.exe
  and ffprobe.exe on PATH (or pass -FfmpegDir).
#>
param(
  [switch]$FromInstalled,
  [string]$InstalledDir = "C:\Program Files\OW VOD Slicer",
  [string]$PythonVersion = "3.12.10",
  [string]$FfmpegDir
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$sidecar = Join-Path $root "src-tauri\sidecar"
New-Item -ItemType Directory -Force $sidecar | Out-Null

# Backend source: always mirror the repo copy (minus caches).
$dest = Join-Path $sidecar "backend"
if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
robocopy (Join-Path $root "backend") $dest /E /XD __pycache__ .venv tests /XF *.pyc .env /NFL /NDL /NJH /NJS | Out-Null
Write-Host "backend   -> $dest"

if ($FromInstalled) {
  foreach ($d in "python", "python-packages", "ffmpeg") {
    $src = Join-Path $InstalledDir "sidecar\$d"
    if (-not (Test-Path $src)) { throw "Not found: $src" }
    robocopy $src (Join-Path $sidecar $d) /E /XD __pycache__ /NFL /NDL /NJH /NJS | Out-Null
    Write-Host "$d -> copied from install"
  }
  exit 0
}

# Embeddable Python
$py = Join-Path $sidecar "python"
if (-not (Test-Path (Join-Path $py "python.exe"))) {
  $zip = Join-Path $env:TEMP "python-$PythonVersion-embed-amd64.zip"
  Invoke-WebRequest "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" -OutFile $zip
  Expand-Archive $zip $py -Force
  # Embedded Python ignores PYTHONPATH when a ._pth file exists, so point it
  # at ../python-packages and enable site (same as the shipped build).
  $tag = ($PythonVersion -split '\.')[0..1] -join ''
  Set-Content -Encoding ascii (Join-Path $py "python$tag._pth") @"
python$tag.zip
.

# Uncomment to run site.main() automatically
import site

..\python-packages
"@
  Write-Host "python    -> embeddable $PythonVersion"
}

# Packages (installed with the system Python matching the embedded version)
$pkgs = Join-Path $sidecar "python-packages"
python -m pip install --upgrade --target $pkgs -r (Join-Path $root "backend\requirements.txt")
Write-Host "packages  -> $pkgs"

# ffmpeg
$ff = Join-Path $sidecar "ffmpeg"
New-Item -ItemType Directory -Force $ff | Out-Null
foreach ($exe in "ffmpeg.exe", "ffprobe.exe") {
  $src = if ($FfmpegDir) { Join-Path $FfmpegDir $exe } else { (Get-Command $exe -ErrorAction Stop).Source }
  Copy-Item $src $ff -Force
}
Write-Host "ffmpeg    -> $ff"
