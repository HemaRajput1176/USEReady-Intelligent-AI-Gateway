Param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$ProjectRoot = "",
    [string]$TempDb = "llm_gateway_restore_verify"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $ProjectRoot) {
    $ProjectRoot = Split-Path -Parent $PSScriptRoot
}

if (-not ($TempDb -match '^[a-zA-Z_][a-zA-Z0-9_]*$') -or $TempDb -eq "llm_gateway") {
    throw "Refusing unsafe target database name: $TempDb"
}

Set-Location $ProjectRoot
$ResolvedDump = (Resolve-Path $BackupFile).Path
if (-not (Test-Path $ResolvedDump)) {
    throw "Backup file not found: $BackupFile"
}

$ShaFile = "$ResolvedDump.sha256"
if (Test-Path $ShaFile) {
    $ExpectedHash = ((Get-Content -Path $ShaFile -TotalCount 1).Split(" ", [System.StringSplitOptions]::RemoveEmptyEntries)[0]).Trim().ToLowerInvariant()
    $ActualHash = (Get-FileHash -Path $ResolvedDump -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($ExpectedHash -ne $ActualHash) {
        throw "Checksum mismatch for $ResolvedDump (expected $ExpectedHash, got $ActualHash)"
    }
    Write-Output "CHECKSUM_VERIFIED=OK ($ActualHash)"
}

$ContainerTmp = "/tmp/restore_verify.dump"
$CountSql = @"
SELECT 'alembic_version', count(*) FROM alembic_version
UNION ALL SELECT 'providers', count(*) FROM providers
UNION ALL SELECT 'models', count(*) FROM models
UNION ALL SELECT 'discovery_runs', count(*) FROM discovery_runs
UNION ALL SELECT 'gateway_requests', count(*) FROM gateway_requests
UNION ALL SELECT 'provider_attempts', count(*) FROM provider_attempts
UNION ALL SELECT 'quota_states', count(*) FROM quota_states
UNION ALL SELECT 'api_keys', count(*) FROM api_keys
UNION ALL SELECT 'admin_audit_logs', count(*) FROM admin_audit_logs
UNION ALL SELECT 'routing_policies', count(*) FROM routing_policies
UNION ALL SELECT 'users', count(*) FROM users
UNION ALL SELECT 'organizations', count(*) FROM organizations
UNION ALL SELECT 'organization_members', count(*) FROM organization_members
UNION ALL SELECT 'saas_plans', count(*) FROM saas_plans
UNION ALL SELECT 'organization_subscriptions', count(*) FROM organization_subscriptions
UNION ALL SELECT 'organization_usage_periods', count(*) FROM organization_usage_periods
UNION ALL SELECT 'organization_usage_ledger', count(*) FROM organization_usage_ledger
UNION ALL SELECT 'email_outbox', count(*) FROM email_outbox
UNION ALL SELECT 'billing_pricing_versions', count(*) FROM billing_pricing_versions
UNION ALL SELECT 'billing_invoices', count(*) FROM billing_invoices
UNION ALL SELECT 'billing_transactions', count(*) FROM billing_transactions
UNION ALL SELECT 'billing_webhook_events', count(*) FROM billing_webhook_events;
"@

try {
    "DROP DATABASE IF EXISTS $TempDb;`nCREATE DATABASE $TempDb;" | docker compose exec -T postgres sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1' | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Failed creating isolated temp DB $TempDb" }

    docker cp $ResolvedDump "llm-gateway-postgres:$ContainerTmp"
    if ($LASTEXITCODE -ne 0) { throw "Failed copying dump file into postgres container" }

    docker compose exec -T -e "TEMP_DB=$TempDb" -e "RESTORE_FILE=$ContainerTmp" postgres sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" pg_restore -U "$POSTGRES_USER" -d "$TEMP_DB" --no-owner --no-privileges "$RESTORE_FILE"'
    if ($LASTEXITCODE -ne 0) {
        throw "pg_restore into $TempDb failed with exit code $LASTEXITCODE"
    }

    $SourceCounts = ($CountSql | docker compose exec -T postgres sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -A') -join "`n"
    $RestoredCounts = ($CountSql | docker compose exec -T -e "TEMP_DB=$TempDb" postgres sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -U "$POSTGRES_USER" -d "$TEMP_DB" -t -A') -join "`n"

    if ($SourceCounts -ne $RestoredCounts) {
        throw "Row count mismatch between active DB and restored DB!`nSource:`n$SourceCounts`nRestored:`n$RestoredCounts"
    }

    Write-Output "RESTORE_VERIFIED=OK"
    Write-Output "TEMP_DB=$TempDb"
    Write-Output "TABLES_VERIFIED=22"
    Write-Output "ROW_COUNTS_MATCH=True"
    Write-Output $RestoredCounts
}
finally {
    docker compose exec -T -e "RESTORE_FILE=$ContainerTmp" postgres sh -c 'rm -f "$RESTORE_FILE"' | Out-Null
    "DROP DATABASE IF EXISTS $TempDb;" | docker compose exec -T postgres sh -c 'PGPASSWORD="$POSTGRES_PASSWORD" psql -U "$POSTGRES_USER" -d postgres' | Out-Null
}
