# Stop ONLY the VisionLayer-owned MediaMTX (and, unless -KeepPublisher, the owned publisher first).
param([switch]$KeepPublisher)
. (Join-Path $PSScriptRoot "_vcam_common.ps1")
if (-not $KeepPublisher) {
  if (Stop-OwnedProcess "publisher" $BinFfmpeg) { Write-Host "Publisher stopped." }
}
if (Stop-OwnedProcess "mediamtx" $BinMtx) { Write-Host "MediaMTX stopped." } else { Write-Host "No VisionLayer-owned MediaMTX is running." }
$h = Get-PortListenerPid $RtspPort
if ($h) { Write-Host "NOTE: port $RtspPort is still held by PID $h (not VisionLayer-owned; left untouched)." }
exit 0
