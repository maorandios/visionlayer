# Start the VisionLayer-owned MediaMTX (localhost-only RTSP on 127.0.0.1:8554).
# - Never launched by normal VisionLayer startup (manual dev tool).
# - Refuses to start a duplicate; refuses if :8554 is held by a process we do not own.
# - Bounded startup wait. Exit 0 = running, 1 = failure.
param([int]$StartupTimeoutSec = 15)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "_vcam_common.ps1")
Initialize-VcamRunDir

if (-not (Test-Path $BinMtx)) {
  Write-Host "ERROR: MediaMTX binary missing ($BinMtx). Run: infra\mediamtx\scripts\dev_vcam_install.ps1"; exit 1
}
$own = Get-OwnedProcess "mediamtx" $BinMtx
if ($own) { Write-Host "MediaMTX already running (owned PID $($own.Id)) on 127.0.0.1:$RtspPort. Nothing to do."; exit 0 }

$holder = Get-PortListenerPid $RtspPort
if ($holder) {
  $name = (Get-Process -Id $holder -ErrorAction SilentlyContinue).ProcessName
  Write-Host "ERROR: port $RtspPort is already in use by PID $holder ($name), which is NOT a VisionLayer-owned MediaMTX."
  Write-Host "       Not touching it. Stop that application or change rtspAddress in infra\mediamtx\mediamtx.yml."; exit 1
}

$log = Join-Path $RunDir "mediamtx.log"
if (Test-Path $log) { Move-Item $log (Join-Path $RunDir "mediamtx.prev.log") -Force -ErrorAction SilentlyContinue }
$sw = [Diagnostics.Stopwatch]::StartNew()
# No stream redirection on purpose: Start-Process then uses ShellExecute (no handle inheritance), so a caller
# capturing this script's output through a pipe is not kept waiting by the long-lived child. Logs go to
# run/mediamtx.log via the MediaMTX config.
$p = Start-Process -FilePath $BinMtx -ArgumentList @("`"$MtxConfig`"") -WorkingDirectory $VcamRoot -WindowStyle Hidden -PassThru
Save-OwnedProcess "mediamtx" $p

$ok = Wait-Until { (Get-PortListenerPid $RtspPort) -eq $p.Id -or $p.HasExited } $StartupTimeoutSec 100
if ($p.HasExited -or -not $ok -or (Get-PortListenerPid $RtspPort) -ne $p.Id) {
  Write-Host "ERROR: MediaMTX did not start listening on 127.0.0.1:$RtspPort within ${StartupTimeoutSec}s (exited=$($p.HasExited))."
  Show-LogTail $log
  Stop-OwnedProcess "mediamtx" $BinMtx | Out-Null
  exit 1
}
Write-Host ("MediaMTX started: PID {0}, rtsp://127.0.0.1:{1}/ , ready in {2} ms" -f $p.Id, $RtspPort, $sw.ElapsedMilliseconds)
Write-Host "Log: $log"
exit 0
