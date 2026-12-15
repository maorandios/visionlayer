# Stop ONLY the VisionLayer-owned FFmpeg publisher (verified by PID file + exe path + start time).
. (Join-Path $PSScriptRoot "_vcam_common.ps1")
if (Stop-OwnedProcess "publisher" $BinFfmpeg) { Write-Host "Publisher stopped." } else { Write-Host "No VisionLayer-owned publisher is running." }
exit 0
