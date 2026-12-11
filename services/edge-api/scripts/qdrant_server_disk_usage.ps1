# ADMINISTRATIVE measurement of the Qdrant Server volume (not exposed by the Qdrant API / the app).
# Read-only: runs `du` inside the operational container. Label results as "administrative measurement".
param([string]$Container = "visionlayer-qdrant")
$total = docker exec $Container du -sb /qdrant/storage 2>$null
Write-Host "storage total (bytes): $total"
Write-Host "--- per collection (bytes) ---"
docker exec $Container sh -c 'for d in /qdrant/storage/collections/*; do du -sb "$d"; done' 2>$null
Write-Host "--- container memory ---"
docker stats $Container --no-stream --format "{{.MemUsage}} | cpu {{.CPUPerc}}"
