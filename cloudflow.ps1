<#
CPLAN cloud flow - puts the Week Ahead flow definition on the clipboard, ready
to paste into the flow factory. See pipeline\cloud\README.md.

Usage (from the repo root, or just double-click cloudflow.cmd):
  .\cloudflow.ps1            # test flow: writes WeekAhead_cloud.html
  .\cloudflow.ps1 -Live      # live flow: writes WeekAhead.html
  .\cloudflow.ps1 -Ask       # ask for the addresses again
  .\cloudflow.ps1 -Compare   # is the cloud page the same as the live one?
#>
param(
    [switch]$Live,
    [switch]$Ask,
    [switch]$Compare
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
    exit 1
}

$options = @((Join-Path $root "pipeline\scripts\prepare_cloud_flow.py"))
if ($Live) { $options += "--live" }
if ($Ask) { $options += "--ask" }
if ($Compare) { $options += "--compare" }
& $python @options
exit $LASTEXITCODE
