# Stop the operational Qdrant Server container (data persists in the named volume).
# Uses `docker compose stop` only: no `down -v`, no volume removal, no other containers touched.
$ErrorActionPreference = "Continue"
$RepoRoot = Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent
$Compose = Join-Path $RepoRoot "infra\docker\docker-compose.qdrant.yml"
cmd.exe /c "docker compose -f `"$Compose`" stop 2>&1" | ForEach-Object { Write-Host "$_" }
Write-Host "Qdrant stopped. Volume 'visionlayer-qdrant-data' preserved."
