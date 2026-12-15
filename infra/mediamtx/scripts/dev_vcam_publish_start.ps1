# Start the VisionLayer-owned FFmpeg publisher: loops an existing MP4 as a real-time
# RTSP "virtual camera" at rtsp://127.0.0.1:8554/cam01 (stream copy, no transcoding).
# Looping is done by the publisher (-stream_loop -1) and is NOT a camera reconnect: the RTSP
# session stays up across loops. If the session drops (MediaMTX restart/kill) ffmpeg exits and
# must be restarted with this script (no auto-reconnect by design).
param(
  [string]$Source = "",
  [int]$StartupTimeoutSec = 20
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "_vcam_common.ps1")
if (-not $Source) { $Source = $DefaultSource }
Initialize-VcamRunDir

if (-not (Test-Path $BinFfmpeg)) { Write-Host "ERROR: FFmpeg missing. Run: infra\mediamtx\scripts\dev_vcam_install.ps1"; exit 1 }
if (-not (Test-Path $Source)) { Write-Host "ERROR: source video not found: $Source"; exit 1 }

$own = Get-OwnedProcess "publisher" $BinFfmpeg
if ($own) { Write-Host "Publisher already running (owned PID $($own.Id)). Nothing to do."; exit 0 }

if (-not (Get-PortListenerPid $RtspPort)) {
  Write-Host "ERROR: nothing is listening on 127.0.0.1:$RtspPort. Start MediaMTX first: infra\mediamtx\scripts\dev_mediamtx_start.ps1"; exit 1
}

$log = Join-Path $RunDir "publisher.log"
$ffArgs = @(
  "-hide_banner", "-loglevel", "info", "-nostdin", "-nostats",
  "-re", "-stream_loop", "-1",
  "-i", "`"$Source`"",
  "-map", "0:v:0", "-c", "copy", "-an",
  "-f", "rtsp", "-rtsp_transport", "tcp",
  $RtspUrl
)
if (Test-Path $log) { Move-Item $log (Join-Path $RunDir "publisher.prev.log") -Force -ErrorAction SilentlyContinue }
# ffmpeg logs to a file via FFREPORT (no stream redirection -> ShellExecute -> no inherited pipe handles).
$env:FFREPORT = "file=" + ($log -replace "\\", "/" -replace ":", "\:") + ":level=32"
$sw = [Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath $BinFfmpeg -ArgumentList $ffArgs -WorkingDirectory $RepoRoot -WindowStyle Hidden -PassThru
Remove-Item Env:\FFREPORT -ErrorAction SilentlyContinue
Save-OwnedProcess "publisher" $p

# Ready = ffmpeg still alive and the stream is readable by an independent ffprobe.
$ready = $false
$deadline = (Get-Date).AddSeconds($StartupTimeoutSec)
while ((Get-Date) -lt $deadline -and -not $p.HasExited) {
  Start-Sleep -Milliseconds 400
  $out = & $BinFfprobe -v error -rtsp_transport tcp -timeout 3000000 -select_streams v:0 -show_entries stream=codec_name -of csv=p=0 $RtspUrl 2>$null
  if ($LASTEXITCODE -eq 0 -and "$out".Trim() -eq "h264") { $ready = $true; break }
}
if (-not $ready) {
  Write-Host "ERROR: publisher did not produce a readable stream within ${StartupTimeoutSec}s (ffmpeg exited=$($p.HasExited))."
  Show-LogTail $log
  Stop-OwnedProcess "publisher" $BinFfmpeg | Out-Null
  exit 1
}
Write-Host ("Publisher started: PID {0}, source {1}, stream {2}, readable in {3} ms" -f $p.Id, $Source, $RtspUrl, $sw.ElapsedMilliseconds)
exit 0
