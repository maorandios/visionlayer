# Download + verify the pinned MediaMTX and FFmpeg binaries (see infra/mediamtx/versions.json).
# Binaries are git-ignored (infra/mediamtx/bin). Safe to re-run: skips if already installed.
param([switch]$Force)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "_vcam_common.ps1")
$ProgressPreference = "SilentlyContinue"
$v = Get-Content (Join-Path $VcamRoot "versions.json") -Raw | ConvertFrom-Json
$dl = Join-Path $VcamRoot "downloads"
New-Item -ItemType Directory -Force $dl | Out-Null

function Get-Verified([string]$Url, [string]$Sha, [string]$Out) {
  if (-not (Test-Path $Out) -or (Get-FileHash $Out -Algorithm SHA256).Hash.ToLower() -ne $Sha) {
    Write-Host "Downloading $Url"
    Invoke-WebRequest $Url -OutFile $Out -UseBasicParsing -TimeoutSec 300
  }
  $h = (Get-FileHash $Out -Algorithm SHA256).Hash.ToLower()
  if ($h -ne $Sha) { Remove-Item $Out -Force; throw "SHA256 mismatch for $Out (got $h, expected $Sha). File removed." }
}

if ($Force -or -not (Test-Path $BinMtx)) {
  $z = Join-Path $dl "mediamtx.zip"
  Get-Verified $v.mediamtx.url $v.mediamtx.sha256 $z
  Expand-Archive $z -DestinationPath (Join-Path $VcamRoot "bin\mediamtx") -Force
}
if ($Force -or -not ((Test-Path $BinFfmpeg) -and (Test-Path $BinFfprobe))) {
  $z = Join-Path $dl "ffmpeg.zip"
  Get-Verified $v.ffmpeg.url $v.ffmpeg.sha256 $z
  $tmp = Join-Path $dl "_ff"
  Expand-Archive $z -DestinationPath $tmp -Force
  $src = Get-ChildItem $tmp -Directory | Select-Object -First 1
  $dst = Join-Path $VcamRoot "bin\ffmpeg"
  New-Item -ItemType Directory -Force $dst | Out-Null
  Copy-Item "$($src.FullName)\bin\ffmpeg.exe", "$($src.FullName)\bin\ffprobe.exe", "$($src.FullName)\LICENSE" $dst -Force
  Remove-Item $tmp -Recurse -Force
}
Write-Host "MediaMTX: $(& $BinMtx --version)"
Write-Host "FFmpeg:   $((& $BinFfmpeg -version | Select-Object -First 1))"
