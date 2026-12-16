<#
CPLAN agent flow - puts the agent pack flow definition on the clipboard, ready
to paste into the flow factory. See pipeline\cloud\AGENT_PACK.md.

Usage (from the repo root, or just double-click agentflow.cmd):
  .\agentflow.ps1            # test flow: writes to CPLAN\cloud\agent-test
  .\agentflow.ps1 -Live      # live flow: writes to CPLAN\agent
  .\agentflow.ps1 -Ask       # ask for the script again
  .\agentflow.ps1 -Compare   # are the test files the same as the agent's?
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

$options = @((Join-Path $root "pipeline\scripts\prepare_agent_flow.py"))
if ($Live) { $options += "--live" }
if ($Ask) { $options += "--ask" }
if ($Compare) { $options += "--compare" }
& $python @options
exit $LASTEXITCODE
