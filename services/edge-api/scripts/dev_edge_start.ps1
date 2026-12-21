# Start a single authoritative VisionLayer development runtime.
#
#   dev_edge_start.ps1                       # Qdrant Server (Docker) + backend on :8024
#   dev_edge_start.ps1 -Web                  # ... and the Next.js frontend on :3000 (reused if already up)
#   dev_edge_start.ps1 -VectorDb local       # explicit embedded Qdrant Local, no Docker (isolated/dev/rollback)
#
# Flow: verify Docker -> start Qdrant Server -> wait for health (bounded) -> stop any previous
# VisionLayer backend -> start backend -> report version / PID / vector DB mode.
# There is NO automatic fallback from Server to Local: if Qdrant cannot be started the script fails.
param(
  [int]$Port = 8024,
  [string]$SemanticDataDir = "",
  [ValidateSet("server", "local")][string]$VectorDb = "server",
  [string]$QdrantUrl = "http://127.0.0.1:6333",
  [string]$LocalPath = "",
  [switch]$SkipQdrant,
  [switch]$Web,
  [int]$StartupWaitSec = 90
)
$ErrorActionPreference = "Stop"
$EdgeApi = Split-Path $PSScriptRoot -Parent
$RepoRoot = Split-Path (Split-Path $EdgeApi -Parent) -Parent
$Py = Join-Path $EdgeApi ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Missing venv python: $Py" }

# 1-3) Vector database
if ($VectorDb -eq "server") {
  if (-not $SkipQdrant) { & (Join-Path $PSScriptRoot "dev_qdrant_start.ps1") -Url $QdrantUrl }
  $env:VL_VECTOR_DB_MODE = "server"
  $env:VL_QDRANT_URL = $QdrantUrl
} else {
  Write-Host "Vector DB: embedded Qdrant LOCAL (explicit). Docker not required."
  $env:VL_VECTOR_DB_MODE = "local"
  Remove-Item Env:VL_QDRANT_URL -ErrorAction SilentlyContinue
  if ($LocalPath) { $env:VL_QDRANT_LOCAL_PATH = $LocalPath }
}

# 4) Backend (single authoritative instance; stops only previous VisionLayer uvicorn processes)
& (Join-Path $PSScriptRoot "dev_edge_stop.ps1")

# Detector selection is persisted in data/config/detector_runtime.json.
# Explicit VISION_YOLOX_* environment variables still override that file.
$DetectorCfg = Join-Path $RepoRoot "data\config\detector_runtime.json"
if (Test-Path $DetectorCfg) {
  Write-Host "Detector config: $DetectorCfg"
} else {
  Write-Host "Detector config: none persisted; runtime falls back to yolox_s unless VISION_YOLOX_* is set"
}

$env:VL_ENV = if ($env:VL_ENV) { $env:VL_ENV } else { "development" }
$env:VL_RUNTIME_PORT = "$Port"
$env:VL_BUILD_ID = "phase31-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
if ($SemanticDataDir) { $env:VL_SEMANTIC_DATA_DIR = $SemanticDataDir }

$out = Join-Path $EdgeApi "data\uvicorn_dev_out.log"
$err = Join-Path $EdgeApi "data\uvicorn_dev_err.log"
New-Item -ItemType Directory -Force -Path (Split-Path $out) | Out-Null

$p = Start-Process -FilePath $Py `
  -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$Port") `
  -WorkingDirectory $EdgeApi `
  -RedirectStandardOutput $out `
  -RedirectStandardError $err `
  -PassThru `
  -WindowStyle Hidden

$health = $null
$deadline = (Get-Date).AddSeconds($StartupWaitSec)
while ((Get-Date) -lt $deadline) {
  Start-Sleep -Seconds 2
  if ($p.HasExited) { break }
  try { $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/health" -TimeoutSec 5; break } catch { }
}
if (-not $health) {
  Write-Host "Backend health failed. stderr tail:"; Get-Content $err -Tail 40 -ErrorAction SilentlyContinue
  throw "Backend did not become healthy within $StartupWaitSec s"
}
Write-Host ""
Write-Host "Backend  : http://127.0.0.1:$Port  version=$($health.version)  PID=$($health.pid)  build=$($health.build_id)"
$v = $health.vector_db
$reach = if ($null -eq $v.reachable) { "n/a" } elseif ($v.reachable) { "reachable" } else { "UNREACHABLE" }
Write-Host "Vector DB: mode=$($v.mode)  url=$($v.url)  $reach  latency_ms=$($v.latency_ms)"
Write-Host "Diagnostics: http://127.0.0.1:$Port/api/v1/dev/runtime  (needs login)  |  /api/v1/semantic/status"
Write-Host "BUILD_ID=$($env:VL_BUILD_ID)"

# 5) Frontend (preserve if already listening)
if ($Web) {
  $listening = Get-NetTCPConnection -LocalPort 3000 -State Listen -ErrorAction SilentlyContinue
  if ($listening) {
    Write-Host "Frontend : already running on :3000 (preserved)"
  } else {
    $env:NEXT_PUBLIC_API_URL = "http://127.0.0.1:$Port"
    Start-Process -FilePath "cmd.exe" -ArgumentList @("/c", "npm run dev -- --hostname 127.0.0.1 --port 3000") `
      -WorkingDirectory (Join-Path $RepoRoot "apps\web") -WindowStyle Hidden | Out-Null
    Write-Host "Frontend : starting on http://127.0.0.1:3000 (NEXT_PUBLIC_API_URL=http://127.0.0.1:$Port)"
  }
}
