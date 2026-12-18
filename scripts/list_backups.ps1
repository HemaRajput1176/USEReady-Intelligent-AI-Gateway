Param(
    [string]$ProjectRoot = "",
    [int]$KeepLatestRecommendation = 7
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $ProjectRoot) {
    $ProjectRoot = Split-Path -Parent $PSScriptRoot
}

$BackupDir = Join-Path $ProjectRoot "backups"
if (-not (Test-Path $BackupDir)) {
    Write-Output "BACKUP_COUNT=0"
    Write-Output "NOTE=Backups directory does not exist yet."
    exit 0
}

$Dumps = Get-ChildItem -Path $BackupDir -Filter "*.dump" | Sort-Object LastWriteTimeUtc -Descending
Write-Output "BACKUP_COUNT=$($Dumps.Count)"
Write-Output "RETENTION_GUIDANCE=Keep at least $KeepLatestRecommendation recent verified dumps plus 1 pre-migration dump per Alembic release. This script never deletes backups automatically."

foreach ($Dump in $Dumps) {
    $ShaPath = "$($Dump.FullName).sha256"
    $ShaStatus = "MISSING_SHA256"
    if (Test-Path $ShaPath) {
        $Expected = ((Get-Content -Path $ShaPath -TotalCount 1).Split(" ", [System.StringSplitOptions]::RemoveEmptyEntries)[0]).Trim().ToLowerInvariant()
        $Actual = (Get-FileHash -Path $Dump.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($Expected -eq $Actual) {
            $ShaStatus = "SHA256_OK"
        } else {
            $ShaStatus = "SHA256_MISMATCH"
        }
    }
    Write-Output "$($Dump.Name) | bytes=$($Dump.Length) | utc=$($Dump.LastWriteTimeUtc.ToString('yyyy-MM-ddTHH:mm:ssZ')) | $ShaStatus"
}
