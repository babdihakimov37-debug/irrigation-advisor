# Daily decision job for this PC (Windows Task Scheduler, 12:20 and 18:20 Asia/Tashkent = 07:20Z / 13:20Z).
# GitHub Actions collects the forecasts but its database is thrown away after each run, so the stored
# recommendations only exist in the local PostgreSQL. This job pulls the committed raw data, replays it
# (rebuild is append-only and idempotent), then builds features and stores the advice for cutoff-passed days.
# It never calls Open-Meteo, so it cannot clash with the GitHub collector.
$ErrorActionPreference = "Continue"
$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $repo ".venv\Scripts\python.exe"
$logDir = Join-Path $repo "logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir "daily_advise.log"
Set-Location $repo
function Write-Step($text) { "$(Get-Date -Format s) $text" | Out-File -Append -Encoding utf8 $log }
Write-Step "start"
git pull --ff-only -q 2>&1 | Out-File -Append -Encoding utf8 $log
if ($LASTEXITCODE -ne 0) { Write-Step "git pull failed (local changes or diverged); using the data already on disk" }
foreach ($cmd in @("rebuild", "build-features", "advise")) {
    & $py -m irrigation $cmd 2>&1 | Select-Object -Last 3 | Out-File -Append -Encoding utf8 $log
    Write-Step "$cmd exit $LASTEXITCODE"
}
