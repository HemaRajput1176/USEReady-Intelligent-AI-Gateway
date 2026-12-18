Param(
    [string]$ProjectRoot = ""
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

if (-not $ProjectRoot) {
    $ProjectRoot = Split-Path -Parent $PSScriptRoot
}

Set-Location $ProjectRoot
$ProbeKey = "gw:ops:probe:" + [guid]::NewGuid().ToString("N")

# Non-destructive authenticated Redis persistence & capacity check (zero secrets output, zero FLUSH commands)
$CheckCmd = @"
set -e
if [ -n "`$REDIS_PASSWORD" ]; then
  export REDISCLI_AUTH="`$REDIS_PASSWORD"
fi
PING_RES=`$(redis-cli ping)
if [ "`$PING_RES" != "PONG" ]; then
  echo "REDIS_PING=FAILED"
  exit 1
fi
AOF=`$(redis-cli --raw CONFIG GET appendonly | tail -n 1)
POLICY=`$(redis-cli --raw CONFIG GET maxmemory-policy | tail -n 1)
MAXMEM=`$(redis-cli --raw CONFIG GET maxmemory | tail -n 1)
USED_MEM=`$(redis-cli INFO memory | grep '^used_memory_human:' | cut -d: -f2 | tr -d '\r')
AOF_LAST=`$(redis-cli INFO persistence | grep '^aof_last_bgrewrite_status:' | cut -d: -f2 | tr -d '\r')
redis-cli SET "$ProbeKey" "ok" EX 30 >/dev/null
VAL=`$(redis-cli --raw GET "$ProbeKey")
redis-cli DEL "$ProbeKey" >/dev/null
if [ "`$VAL" != "ok" ]; then
  echo "REDIS_ROUNDTRIP=FAILED"
  exit 1
fi
echo "REDIS_PING=PONG"
echo "REDIS_APPENDONLY=`$AOF"
echo "REDIS_MAXMEMORY_POLICY=`$POLICY"
echo "REDIS_MAXMEMORY_BYTES=`$MAXMEM"
echo "REDIS_USED_MEMORY=`$USED_MEM"
echo "REDIS_AOF_STATUS=`$AOF_LAST"
echo "REDIS_PROBE_CLEANUP=OK"
"@ -replace "`r`n", "`n"

$CheckBytes = [System.Text.Encoding]::ASCII.GetBytes($CheckCmd)
$EncodedScript = [Convert]::ToBase64String($CheckBytes)
$Output = docker compose exec -T redis sh -c "printf '%s' '$EncodedScript' | base64 -d | sh"
if ($LASTEXITCODE -ne 0) {
    throw "Redis persistence check failed with exit code $LASTEXITCODE"
}
$Output | ForEach-Object { Write-Output $_ }
