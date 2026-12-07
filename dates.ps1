<#
CPLAN date check - run it when the export has changed, or when a time on the
Week Ahead page looks wrong.

Reads the date fields of all four activity lists (Internal, External and both
archives) raw, before the pipeline parses them, and shows:
  - the formats each list writes, per field, with one example each
  - how many dates carry a time and how many are a date only (00:00)
  - values the pipeline cannot read - those rows drop out of every report
  - end dates before their start
  - which clock the start times are on: the Week Ahead page converts them from
    Zurich time to each activity's own zone. If the export holds them as typed
    in that zone instead, the verdict says so and the page shifts them.
  - the same by quarter of entry, with the share that carries a time zone
  - Created / Modified by hour, which shows whether the export writes Zurich
    time or UTC

Read-only. Touches nothing but the CSVs it reads.

Usage (from the repo root, or just double-click dates.cmd):
  .\dates.ps1
  .\dates.ps1 -InputDir "C:\path\to\Input"   # a folder other than the usual one
  .\dates.ps1 -Since 2026-06-01               # only activities entered from then on

Exit code 0 when every start date can be read.
#>
param(
    [string]$InputDir,
    [string]$Since
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
# Same resolution order as the other launchers: CPLAN_PYTHON override, then an
# active venv, then a repo-local .venv.
function Resolve-CplanPython {
    if ($env:CPLAN_PYTHON -and (Test-Path $env:CPLAN_PYTHON)) { return $env:CPLAN_PYTHON }
    if ($env:VIRTUAL_ENV) {
        $p = Join-Path $env:VIRTUAL_ENV "Scripts\python.exe"
        if (Test-Path $p) { return $p }
    }
    $p = Join-Path $root ".venv\Scripts\python.exe"
    if (Test-Path $p) { return $p }
    return $null
}

$python = Resolve-CplanPython
if (-not $python) {
    Write-Host "No Python environment found for CPLAN." -ForegroundColor Red
    Write-Host "Point the launcher at your existing venv once, then open a NEW window:" -ForegroundColor Yellow
    Write-Host '  setx CPLAN_PYTHON "C:\path\to\your\venv\Scripts\python.exe"'
    exit 1
}
Write-Host "Using Python: $python" -ForegroundColor DarkGray

Push-Location $root
$env:PYTHONPATH = "."
try {
    $args = @("-m", "pipeline.scripts.check_dates")
    if ($InputDir) { $args += @("--input", $InputDir) }
    if ($Since) { $args += @("--since", $Since) }

    & $python @args
    $code = $LASTEXITCODE

    if ($code -eq 0) {
        Write-Host "Every start date can be read. The verdict above says which clock they are on." -ForegroundColor Green
    }
    else {
        # Not thrown: the check did its job, and the report above is the answer.
        Write-Host "Some start dates cannot be read - see the report above." -ForegroundColor Yellow
    }
    exit $code
}
finally {
    Pop-Location
}
