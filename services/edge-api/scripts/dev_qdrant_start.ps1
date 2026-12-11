# Start (or reuse) the local OPERATIONAL Qdrant Server container (127.0.0.1:6333).
#   - verifies Docker Desktop is available (optionally launches it, bounded wait)
#   - `docker compose up -d` for infra/docker/docker-compose.qdrant.yml ONLY
#   - waits for /readyz with bounded retries
# Never stops/removes unrelated containers and never touches volumes.
param(
  [string]$Url = "http://127.0.0.1:6333",
  [switch]$NoDockerLaunch,
  [int]$DockerWaitSec = 150,
  [int]$ReadyWaitSec = 60
)
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent
$Compose = Join-Path $RepoRoot "infra\docker\docker-compose.qdrant.yml"
if (-not (Test-Path $Compose)) { throw "Missing compose file: $Compose" }
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
  throw "docker CLI not found. Install Docker Desktop, or run VisionLayer in explicit Local mode: dev_edge_start.ps1 -VectorDb local"
}

function Test-Docker { cmd.exe /c "docker info --format {{.ServerVersion}} >nul 2>&1"; return ($LASTEXITCODE -eq 0) }

if (-not (Test-Docker)) {
  if ($NoDockerLaunch) { throw "Docker daemon is not running (start Docker Desktop, or use -VectorDb local)." }
  $dd = @("$env:ProgramFiles\Docker\Docker\Docker Desktop.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
  if (-not $dd) { throw "Docker daemon is not running and Docker Desktop was not found." }
  Write-Host "Starting Docker Desktop (waiting up to $DockerWaitSec s)..."
  Start-Process $dd | Out-Null
  $deadline = (Get-Date).AddSeconds($DockerWaitSec)
  while (-not (Test-Docker)) {
    if ((Get-Date) -gt $deadline) { throw "Docker daemon did not become ready within $DockerWaitSec s." }
    Start-Sleep -Seconds 3
  }
}
Write-Host "Docker daemon OK."

# docker writes progress to stderr; merge streams in cmd.exe so PowerShell never sees ErrorRecords.
cmd.exe /c "docker compose -f `"$Compose`" up -d 2>&1" | ForEach-Object { Write-Host "$_" }
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed (exit $LASTEXITCODE)" }

$deadline = (Get-Date).AddSeconds($ReadyWaitSec)
$ready = $false
while ((Get-Date) -lt $deadline) {
  try {
    $r = Invoke-WebRequest -Uri "$Url/readyz" -UseBasicParsing -TimeoutSec 3
    if ($r.StatusCode -eq 200) { $ready = $true; break }
  } catch { }
  Start-Sleep -Seconds 2
}
if (-not $ready) { throw "Qdrant Server not ready at $Url within $ReadyWaitSec s (docker logs visionlayer-qdrant)." }
$ver = (Invoke-RestMethod -Uri "$Url/" -TimeoutSec 5).version
Write-Host "Qdrant Server ready: $Url (version $ver)"
