Param(
    [string]$ProjectRoot = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $ProjectRoot) {
    $ProjectRoot = Split-Path -Parent $PSScriptRoot
}

Set-Location $ProjectRoot

Write-Output "=== PRE-MIGRATION SAFETY CHECK ==="
docker compose exec -T postgres sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
if ($LASTEXITCODE -ne 0) { throw "PostgreSQL container is not ready." }

$CurrentRev = (docker compose exec -T backend alembic current) -join " "
Write-Output "CURRENT_ALEMBIC=$CurrentRev"

$BackupScript = Join-Path $PSScriptRoot "backup_postgres.ps1"
$BackupOut = & $BackupScript -ProjectRoot $ProjectRoot
$BackupOut | ForEach-Object { Write-Output $_ }

$BackupFileLine = $BackupOut | Where-Object { $_ -like "BACKUP_FILE=*" } | Select-Object -First 1
if (-not $BackupFileLine) {
    throw "Could not determine generated backup file."
}
$BackupName = $BackupFileLine.Split("=", 2)[1].Trim()
$BackupFullPath = Join-Path (Join-Path $ProjectRoot "backups") $BackupName

$RestoreScript = Join-Path $PSScriptRoot "restore_postgres_verify.ps1"
$RestoreOut = & $RestoreScript -BackupFile $BackupFullPath -ProjectRoot $ProjectRoot
$RestoreOut | ForEach-Object { Write-Output $_ }

Write-Output "PRE_MIGRATION_CHECK=OK"
Write-Output "NEXT_COMMAND=docker compose run --rm --no-deps backend alembic upgrade head"
