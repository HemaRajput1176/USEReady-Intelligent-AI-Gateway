Param(
    [string]$ProjectRoot = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $ProjectRoot) {
    $ProjectRoot = Split-Path -Parent $PSScriptRoot
}

Set-Location $ProjectRoot
$BackupDir = Join-Path $ProjectRoot "backups"
if (-not (Test-Path $BackupDir)) {
    New-Item -ItemType Directory -Path $BackupDir | Out-Null
}

$Timestamp = (Get-Date).ToUniversalTime().ToString("yyyyMMdd_HHmmss")
$DumpPath = Join-Path $BackupDir "llm_gateway_$Timestamp.dump"
$ContainerTmp = "/tmp/llm_gateway_$Timestamp.dump"

try {
    # Binary-safe pg_dump via container /tmp + docker cp (avoids PowerShell text-encoding corruption)
    docker compose exec -T postgres sh -c "PGPASSWORD=`"`$POSTGRES_PASSWORD`" pg_dump -U `"`$POSTGRES_USER`" -d `"`$POSTGRES_DB`" --format=custom --no-owner --no-privileges -f $ContainerTmp"
    if ($LASTEXITCODE -ne 0) {
        throw "PostgreSQL pg_dump failed with exit code $LASTEXITCODE"
    }

    docker cp "llm-gateway-postgres:$ContainerTmp" $DumpPath
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $DumpPath)) {
        throw "Failed to copy dump artifact from postgres container"
    }
}
finally {
    docker compose exec -T postgres rm -f $ContainerTmp | Out-Null
}

$FileInfo = Get-Item $DumpPath
if ($FileInfo.Length -le 0) {
    throw "Generated dump file is empty: $DumpPath"
}

$Hash = (Get-FileHash -Path $DumpPath -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -Path "$DumpPath.sha256" -Value "$Hash  $($FileInfo.Name)" -Encoding ascii

Write-Output "BACKUP_STATUS=OK"
Write-Output "BACKUP_FILE=$($FileInfo.Name)"
Write-Output "BACKUP_BYTES=$($FileInfo.Length)"
Write-Output "BACKUP_SHA256=$Hash"
