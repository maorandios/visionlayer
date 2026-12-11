# Stop VisionLayer edge-api uvicorn processes only (safe).
# Does not kill unrelated Python apps, Docker containers or the Qdrant Server.
#   -Force      skip the graceful (Ctrl+C -> FastAPI lifespan shutdown) attempt
#   -Qdrant     also stop the operational Qdrant container (data volume preserved)
param(
  [switch]$Force,
  [switch]$Qdrant,
  [int]$GracefulWaitSec = 20
)
$ErrorActionPreference = "Continue"
$killed = @()

# --- collect VisionLayer uvicorn processes (command line must reference VISIONLAYER + uvicorn + app.main) ---
$targets = @()
Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | ForEach-Object {
  $cmd = $_.CommandLine
  if (-not $cmd) { return }
  if ($cmd -match 'VISIONLAYER' -and $cmd -match 'uvicorn' -and $cmd -match 'app\.main') { $targets += $_.ProcessId }
}
# venv python running uvicorn from edge-api (ExecutablePath based)
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | ForEach-Object {
  if ($_.ExecutablePath -and ($_.ExecutablePath -match 'VISIONLAYER[\\/]+services[\\/]+edge-api[\\/]+\.venv') -and $_.CommandLine -match 'uvicorn') {
    if ($targets -notcontains $_.ProcessId) { $targets += $_.ProcessId }
  }
}

# --- graceful: deliver Ctrl+C to the process console from a short-lived child PowerShell ---
function Send-CtrlC([int]$TargetPid) {
  $code = @'
Add-Type -Namespace VL -Name K32 -MemberDefinition @"
[System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError=true)] public static extern bool FreeConsole();
[System.Runtime.InteropServices.DllImport("kernel32.dll", SetLastError=true)] public static extern bool AttachConsole(uint pid);
[System.Runtime.InteropServices.DllImport("kernel32.dll")] public static extern bool SetConsoleCtrlHandler(System.IntPtr h, bool add);
[System.Runtime.InteropServices.DllImport("kernel32.dll")] public static extern bool GenerateConsoleCtrlEvent(uint ev, uint grp);
"@
[VL.K32]::FreeConsole() | Out-Null
if ([VL.K32]::AttachConsole(__PID__)) {
  [VL.K32]::SetConsoleCtrlHandler([System.IntPtr]::Zero, $true) | Out-Null
  [VL.K32]::GenerateConsoleCtrlEvent(0, 0) | Out-Null
  Start-Sleep -Milliseconds 800
  [VL.K32]::FreeConsole() | Out-Null
}
'@
  $code = $code.Replace("__PID__", "$TargetPid")
  $enc = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($code))
  Start-Process -FilePath "powershell.exe" -ArgumentList @("-NoProfile", "-NonInteractive", "-EncodedCommand", $enc) `
    -WindowStyle Hidden -Wait | Out-Null
}

if ($targets.Count -gt 0 -and -not $Force) {
  # The venv launcher python.exe may spawn the real interpreter; signal each console owner once.
  $sent = @()
  foreach ($t in $targets) {
    $proc = Get-Process -Id $t -ErrorAction SilentlyContinue
    if (-not $proc) { continue }
    Write-Host "Graceful stop (Ctrl+C) PID $t"
    Send-CtrlC $t
    $sent += $t
  }
  $deadline = (Get-Date).AddSeconds($GracefulWaitSec)
  while ((Get-Date) -lt $deadline) {
    $alive = $targets | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue }
    if (-not $alive) { break }
    Start-Sleep -Milliseconds 500
  }
  foreach ($t in $targets) {
    if (-not (Get-Process -Id $t -ErrorAction SilentlyContinue)) { $killed += $t }
  }
}

# --- force whatever is still alive ---
foreach ($t in $targets) {
  if (Get-Process -Id $t -ErrorAction SilentlyContinue) {
    Write-Host "Force stopping PID $t"
    Stop-Process -Id $t -Force -ErrorAction SilentlyContinue
    $killed += $t
  }
}

# Orphaned multiprocessing children whose parent was a dead VisionLayer uvicorn (:8000 zombies).
Get-CimInstance Win32_Process -Filter "Name='python.exe'" | ForEach-Object {
  $cmd = $_.CommandLine
  if (-not $cmd) { return }
  if ($cmd -match 'multiprocessing\.spawn' -and $cmd -match 'parent_pid=(\d+)') {
    $pp = [int]$Matches[1]
    $parentAlive = Get-Process -Id $pp -ErrorAction SilentlyContinue
    if (-not $parentAlive) {
      $net = netstat -ano | Select-String ":8000|:8024"
      $stale = $false
      foreach ($line in $net) {
        if ($line -match "\s$pp\s*$") { $stale = $true }
      }
      if ($stale -or ($killed -contains $pp)) {
        Write-Host "Stopping orphaned VL spawn PID $($_.ProcessId) (dead parent $pp)"
        Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        $killed += $_.ProcessId
      }
    }
  }
}
Start-Sleep -Seconds 1
Write-Host "Stopped: $($killed -join ', ')"
Write-Host "Note: orphaned LISTENING sockets on :8000 with missing PIDs may remain until reboot; use port 8024."
netstat -ano | findstr "LISTENING" | findstr ":8000 :8001 :8024"

if ($Qdrant) { & (Join-Path $PSScriptRoot "dev_qdrant_stop.ps1") }
