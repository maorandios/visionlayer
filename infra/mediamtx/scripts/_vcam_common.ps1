# Shared helpers for the Phase 3.2 virtual camera scripts (dot-source only).
# Ownership model: each process we start is recorded in infra/mediamtx/run/<name>.pid.json
# ({pid, exe, started}). A process is "ours" only if the PID is alive, its executable path
# matches our pinned binary AND its start time matches the recorded one. Nothing else is
# ever stopped.

$script:VcamRoot   = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$script:RepoRoot   = (Resolve-Path (Join-Path $VcamRoot "..\..")).Path
$script:BinMtx     = Join-Path $VcamRoot "bin\mediamtx\mediamtx.exe"
$script:BinFfmpeg  = Join-Path $VcamRoot "bin\ffmpeg\ffmpeg.exe"
$script:BinFfprobe = Join-Path $VcamRoot "bin\ffmpeg\ffprobe.exe"
$script:MtxConfig  = Join-Path $VcamRoot "mediamtx.yml"
$script:RunDir     = Join-Path $VcamRoot "run"
$script:RtspPort   = 8554
$script:CamPath    = "cam01"
$script:RtspUrl    = "rtsp://127.0.0.1:$($script:RtspPort)/$($script:CamPath)"
# Main-road asset (vlab_d7ea01bad217 = "0101.mp4", 1280x720, 25 fps, h264, 18.48 s)
$script:DefaultSource = Join-Path $RepoRoot "data\test-videos\vlab_d7ea01bad217.mp4"

function Initialize-VcamRunDir {
  if (-not (Test-Path $script:RunDir)) { New-Item -ItemType Directory -Force $script:RunDir | Out-Null }
}

function Get-VcamPidFile([string]$Name) { Join-Path $script:RunDir "$Name.pid.json" }

# Returns the owned live Process object, or $null (stale pid files are removed).
function Get-OwnedProcess([string]$Name, [string]$ExePath) {
  $f = Get-VcamPidFile $Name
  if (-not (Test-Path $f)) { return $null }
  try { $rec = Get-Content $f -Raw | ConvertFrom-Json } catch { Remove-Item $f -Force -ErrorAction SilentlyContinue; return $null }
  $p = Get-Process -Id ([int]$rec.pid) -ErrorAction SilentlyContinue
  if (-not $p) { Remove-Item $f -Force -ErrorAction SilentlyContinue; return $null }
  $exeOk = $false
  try { $exeOk = ([string]::Equals($p.Path, $ExePath, [StringComparison]::OrdinalIgnoreCase)) } catch {}
  $startOk = $false
  try { $startOk = ([math]::Abs(($p.StartTime.ToUniversalTime() - [datetime]::Parse($rec.started).ToUniversalTime()).TotalSeconds) -lt 2) } catch {}
  if (-not ($exeOk -and $startOk)) {
    # PID was recycled by an unrelated process: do NOT touch it, just drop our stale record.
    Remove-Item $f -Force -ErrorAction SilentlyContinue
    return $null
  }
  return $p
}

function Save-OwnedProcess([string]$Name, $Proc) {
  Initialize-VcamRunDir
  $rec = [ordered]@{ pid = $Proc.Id; exe = $Proc.Path; started = $Proc.StartTime.ToUniversalTime().ToString("o") }
  ($rec | ConvertTo-Json) | Set-Content -Path (Get-VcamPidFile $Name) -Encoding ASCII
}

function Clear-OwnedRecord([string]$Name) { Remove-Item (Get-VcamPidFile $Name) -Force -ErrorAction SilentlyContinue }

# PID owning a LISTEN socket on the port (any address), or $null.
function Get-PortListenerPid([int]$Port) {
  $c = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($c) { return [int]$c.OwningProcess }
  return $null
}

# Bounded wait; returns $true when the condition scriptblock returns truthy before the timeout.
function Wait-Until([scriptblock]$Cond, [int]$TimeoutSec, [int]$PollMs = 250) {
  $sw = [Diagnostics.Stopwatch]::StartNew()
  while ($sw.Elapsed.TotalSeconds -lt $TimeoutSec) {
    if (& $Cond) { return $true }
    Start-Sleep -Milliseconds $PollMs
  }
  return [bool](& $Cond)
}

function Stop-OwnedProcess([string]$Name, [string]$ExePath, [int]$WaitSec = 5) {
  $p = Get-OwnedProcess $Name $ExePath
  if (-not $p) { Clear-OwnedRecord $Name; return $false }
  $id = $p.Id
  try { Stop-Process -Id $id -ErrorAction Stop } catch {}
  $gone = Wait-Until { -not (Get-Process -Id $id -ErrorAction SilentlyContinue) } $WaitSec
  if (-not $gone) { Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }
  Clear-OwnedRecord $Name
  return $true
}

function Show-LogTail([string]$Path, [int]$Lines = 15) {
  if (Test-Path $Path) { Write-Host "--- last $Lines lines of $Path ---"; Get-Content $Path -Tail $Lines | ForEach-Object { Write-Host $_ } }
}
