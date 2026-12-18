Param(
    [string]$ProjectRoot = "",
    [string]$GatewayBaseUrl = "http://127.0.0.1:3000"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $ProjectRoot) {
    $ProjectRoot = Split-Path -Parent $PSScriptRoot
}

Set-Location $ProjectRoot

Write-Output "=== DOCKER SERVICES ==="
docker compose ps

Write-Output "`n=== CONTAINER RESOURCES ==="
docker stats --no-stream --format "table {{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.MemPerc}}"

Write-Output "`n=== ALEMBIC REVISION ==="
docker compose exec -T backend alembic current

Write-Output "`n=== GATEWAY /health ==="
try {
    $Health = Invoke-RestMethod -Uri "$GatewayBaseUrl/health" -TimeoutSec 5
    Write-Output ("health_status=" + $Health.status + " pg=" + $Health.dependencies.postgresql.status + " redis=" + $Health.dependencies.redis.status + " zero_paid=" + $Health.policy.zero_paid_api_policy)
} catch {
    Write-Output ("HEALTH_CHECK_ERROR=" + $_.Exception.Message)
}

Write-Output "`n=== GATEWAY /ready ==="
try {
    $Ready = Invoke-RestMethod -Uri "$GatewayBaseUrl/ready" -TimeoutSec 5
    Write-Output ("ready=" + $Ready.ready + " status=" + $Ready.status + " billing_mode=" + $Ready.operations.billing_mode + " live_payments=" + $Ready.operations.live_payments_enabled + " auth=" + $Ready.operations.require_auth)
} catch {
    Write-Output ("READY_CHECK_ERROR=" + $_.Exception.Message)
}

Write-Output "`n=== REDIS PERSISTENCE ==="
& (Join-Path $PSScriptRoot "verify_redis_persistence.ps1") -ProjectRoot $ProjectRoot

Write-Output "`n=== BACKUP INVENTORY ==="
& (Join-Path $PSScriptRoot "list_backups.ps1") -ProjectRoot $ProjectRoot
