<#
CPLAN Week Ahead page - leadership activities in the working week ahead and the
three weeks after it, as one HTML page.

The daily refresh (refresh.cmd) writes this page as its fourth step. Use this
launcher only to write it on its own: after fixing a member list, or to see
the page as it would look on another day.

Reads the SharePoint CSV exports straight from the OneDrive sync folder. No
database and no server have to be up.

Usage (from the repo root, or just double-click comingup.cmd):
  .\comingup.ps1                         # write it, then open it
  .\comingup.ps1 -NoOpen                 # write it, leave it closed
  .\comingup.ps1 -Today 2026-12-02       # as if run on that day
  .\comingup.ps1 -Out C:\tmp\page.html   # this exact file
  .\comingup.ps1 -DashboardDir C:\tmp\db # into this dashboard folder (must exist)
  .\comingup.ps1 -OutDir C:\tmp\out      # under C:\tmp\out\coming-up, when there is
                                         # no dashboard folder (must exist)
  .\comingup.ps1 -InputDir C:\tmp\csv    # read from here instead of OneDrive
  .\comingup.ps1 -GebMembers C:\tmp\geb-members.csv  # split GEB / GEB-1

The page always has the same name, WeekAhead.html, and is overwritten on every
run - one link that is always current. It goes to the CPLAN\dashboard folder in
your synced library (or CPLAN_DASHBOARD_DIR). Its header says when the export it
was built from was written.
#>
param(
    [switch]$NoOpen,
    [string]$Today,
    [string]$Out,
    [string]$OutDir,
    [string]$DashboardDir,
    [string]$InputDir,
    [string]$GebMembers
)

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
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
    Write-Host "Or create a repo venv:" -ForegroundColor Yellow
    Write-Host "  py -m venv .venv"
    Write-Host "  .venv\Scripts\python -m pip install pandas openpyxl"
    exit 1
}
Write-Host "Using Python: $python" -ForegroundColor DarkGray

# Resolved against the folder the launcher was started from, before it moves to
# the repository; Combine keeps an absolute path as it is.
if ($OutDir) { $outDirPath = [System.IO.Path]::GetFullPath([System.IO.Path]::Combine((Get-Location).Path, $OutDir)) }
if ($DashboardDir) { $dashboardDirPath = [System.IO.Path]::GetFullPath([System.IO.Path]::Combine((Get-Location).Path, $DashboardDir)) }

Push-Location $root
$env:PYTHONPATH = "."
# Python writes a pipe in the ANSI code page on Windows unless told otherwise,
# and the input-file table it prints is box-drawing characters: without these
# two lines the run dies on a UnicodeEncodeError before writing anything, and a
# non-ASCII folder name in the "Wrote" line would be garbled on the way back.
$env:PYTHONIOENCODING = "utf-8"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
try {
    $args = @("-m", "pipeline.scripts.report_coming_up")
    if ($Today) { $args += @("--today", $Today) }
    if ($Out) { $args += @("--out", $Out) }
    if ($OutDir) { $args += @("--out-dir", $outDirPath) }
    if ($DashboardDir) { $args += @("--dashboard-dir", $dashboardDirPath) }
    if ($InputDir) { $args += @("--input-dir", $InputDir) }
    if ($GebMembers) { $args += @("--geb-members", $GebMembers) }

    Write-Host "== CPLAN Week Ahead page: CSV -> WeekAhead.html ==" -ForegroundColor Cyan
    # Stdout only, streamed and kept: under ErrorActionPreference Stop, PowerShell
    # 5.1 turns a redirected stderr line (a library warning) into a terminating
    # error, so stderr is left to reach the console on its own.
    $output = & $python @args | ForEach-Object { Write-Host $_; $_ }
    if ($LASTEXITCODE -ne 0) { throw "report_coming_up failed (exit code $LASTEXITCODE)" }

    if (-not $NoOpen) {
        $line = $output | Where-Object { "$_" -match "Wrote (.+\.html) \(" } | Select-Object -Last 1
        if ($line -and ("$line" -match "Wrote (.+\.html) \(")) {
            $written = $Matches[1]
            if (Test-Path $written) {
                Write-Host "Opening $written" -ForegroundColor Green
                Start-Process $written
            }
        }
    }
}
catch {
    Write-Host "`nERROR: $_" -ForegroundColor Red
    Write-Host "If it says 'no input files found', the Power Automate export hasn't landed in" -ForegroundColor Yellow
    Write-Host "OneDrive yet, or the files are still cloud-only placeholders (right-click the" -ForegroundColor Yellow
    Write-Host "Input folder -> 'Always keep on this device'). You can also point it at" -ForegroundColor Yellow
    Write-Host "a folder of CSVs directly:  .\comingup.ps1 -InputDir C:\path\to\csv" -ForegroundColor Yellow
    exit 1
}
finally {
    Pop-Location
}
