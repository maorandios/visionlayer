# Check virtual camera health: processes, port, stream codec/resolution/fps and a short
# real-time decode of the stream (delivered fps). Exit 0 = healthy, 1 = unhealthy.
param([int]$ProbeSeconds = 4, [switch]$Json)
. (Join-Path $PSScriptRoot "_vcam_common.ps1")
$r = [ordered]@{ url = $RtspUrl; mediamtx_pid = $null; publisher_pid = $null; port_listening = $false; healthy = $false; problems = @() }

$m = Get-OwnedProcess "mediamtx" $BinMtx;   if ($m) { $r.mediamtx_pid = $m.Id }
$pub = Get-OwnedProcess "publisher" $BinFfmpeg; if ($pub) { $r.publisher_pid = $pub.Id }
$r.port_listening = [bool](Get-PortListenerPid $RtspPort)
if (-not $r.port_listening) { $r.problems += "nothing listening on 127.0.0.1:$RtspPort (run dev_mediamtx_start.ps1)" }
elseif (-not $m) { $r.problems += "port $RtspPort is held by a process not owned by VisionLayer" }
if ($r.port_listening -and -not $pub) { $r.problems += "no owned publisher (run dev_vcam_publish_start.ps1)" }

if ($r.port_listening) {
  $sw = [Diagnostics.Stopwatch]::StartNew()
  $raw = & $BinFfprobe -v error -rtsp_transport tcp -timeout 4000000 -select_streams v:0 `
    -show_entries stream=codec_name,width,height,r_frame_rate,avg_frame_rate,pix_fmt -of json $RtspUrl 2>$null
  $r.probe_ms = $sw.ElapsedMilliseconds
  try {
    $s = ($raw | ConvertFrom-Json).streams[0]
    $r.codec = $s.codec_name; $r.width = $s.width; $r.height = $s.height; $r.fps = $s.r_frame_rate; $r.pix_fmt = $s.pix_fmt
  } catch { $r.problems += "ffprobe could not read $RtspUrl (stream not published?)" }
  if ($r.codec) {
    $tmp = Join-Path ([IO.Path]::GetTempPath()) "vcam_health_$PID.txt"
    $sw.Restart()
    Start-Process -FilePath $BinFfmpeg -NoNewWindow -Wait -RedirectStandardError $tmp -RedirectStandardOutput "NUL" -ArgumentList @(
      "-hide_banner", "-nostdin", "-rtsp_transport", "tcp", "-i", $RtspUrl, "-t", "$ProbeSeconds", "-an", "-f", "null", "-") | Out-Null
    $r.decode_wall_ms = $sw.ElapsedMilliseconds
    $txt = Get-Content $tmp -Raw -ErrorAction SilentlyContinue; Remove-Item $tmp -Force -ErrorAction SilentlyContinue
    $mt = [regex]::Matches($txt, "frame=\s*(\d+)\s+fps=\s*([\d\.]+)")
    if ($mt.Count -gt 0) {
      $frames = [int]$mt[$mt.Count - 1].Groups[1].Value
      $r.frames_decoded = $frames
      # NOTE: wall time includes connect + wait-for-first-keyframe, so frames/wall is NOT the stream fps.
      # Rigorous arrival-time fps is measured by the Phase 3.2 verification harness.
      $sp = [regex]::Matches($txt, "speed=\s*([\d\.]+)x"); if ($sp.Count -gt 0) { $r.realtime_speed = [double]$sp[$sp.Count - 1].Groups[1].Value }
      if ($txt -match "decode|corrupt|error while") { $r.decode_warnings = $true }
      if ($frames -lt ($ProbeSeconds * 15)) { $r.problems += "low frame delivery: $frames frames in ${ProbeSeconds}s" }
    } else { $r.problems += "no frames decoded in ${ProbeSeconds}s" }
  }
}
$r.healthy = ($r.problems.Count -eq 0)
if ($Json) { $r | ConvertTo-Json -Depth 4 } else {
  $r.GetEnumerator() | ForEach-Object { if ($_.Key -ne "problems") { Write-Host ("{0,-16} {1}" -f $_.Key, $_.Value) } }
  if ($r.healthy) { Write-Host "STATUS: HEALTHY" } else { Write-Host "STATUS: UNHEALTHY"; $r.problems | ForEach-Object { Write-Host "  - $_" } }
}
if ($r.healthy) { exit 0 } else { exit 1 }
