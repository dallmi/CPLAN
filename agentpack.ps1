<#
CPLAN agent pack - the calendar report in a shape a retrieval agent can read.

Reads the same SharePoint CSV exports from the same OneDrive sync folder as
report.ps1, through the same scope resolution, and writes the same figures as
plain text and CSV instead of as a styled workbook. Run it with the same period
flags as the report and the two are guaranteed to agree; run it with different
ones and they are two different reports that happen to sit side by side.

Usage (from the repo root, or just double-click agentpack.cmd):
  .\agentpack.ps1                       # the period set in CONFIG, then open the folder
  .\agentpack.ps1 -All                  # every dated activity, whatever CONFIG says
  .\agentpack.ps1 -Year 2026            # one calendar year
  .\agentpack.ps1 -From 2026-01-01 -To 2026-06-30
  .\agentpack.ps1 -NoOpen               # write it, leave the folder closed
  .\agentpack.ps1 -OutDir C:\tmp\out    # deliveries under this folder (must exist)
  .\agentpack.ps1 -InputDir C:\tmp\csv  # read from here instead of OneDrive
  .\agentpack.ps1 -GebMembers C:\tmp\geb-members.xlsx   # split GEB / GEB-1
  .\agentpack.ps1 -AgentDir "C:\...\CPLAN\agent"        # the agent's knowledge folder
  .\agentpack.ps1 -Skills               # also the skill delivery, for later use

Where it writes -- one copy of everything, each in one place:

  CPLAN\agent (the agent's own   the knowledge files, 01-18: what the agent is
  folder, in the synced library) grounded on. Written straight there, so for a
                                 folder-backed knowledge source there is no
                                 upload to do
  <out>\agent-builder\           what is pasted or read, NOT a knowledge file:
                                 instructions.md (replace <ORGANISATION> first),
                                 description.txt, starter-prompts.md,
                                 README.txt, checklist.md (the answer key - an
                                 agent that can read it passes without
                                 computing anything)
  <out>\skills\                  only with -Skills: cplan-skill.zip and the two
                                 other skill archives, agent-instructions.md
                                 and evaluation.csv

<out> is -OutDir, else the CPLAN_OUT_DIR environment variable, else the
OneDrive CPLAN Output folder (beside Input, which keeps only the exports),
else pipeline\output.

The agent's folder is not named here: it sits in a synced document library
under a tenant and a site that differ per machine. Create a folder called
CPLAN\agent inside the library, one or two levels below your user profile,
and the run finds it. -AgentDir names one instead, and so does the
CPLAN_AGENT_DIR environment variable. Without any such folder the knowledge
files go to <out>\agent-builder\upload\, for a hand upload.

Only the numbered knowledge files are written into that folder -- never the
answer key, never the instructions. Numbered files left over from an earlier
run are removed, because a board file under its old number is retrieved
beside the new one and both look current. Anything else in that folder is
left alone.

The member list is the same file report.ps1 takes, and is found without the
flag when it sits in the repository root as geb-members.xlsx or .csv. With it
the pack separates the two levels -- in the breakdown blocks, in the summary,
in the activity rows and in the rules it hands the agent. Without it the two
stay combined and every file reads exactly as it does today, which is the state
every machine that has not been given the list is in.
#>
param(
    [switch]$All,
    [int]$Year,
    [string]$From,
    [string]$To,
    [switch]$NoOpen,
    [Alias("Out")]
    [string]$OutDir,
    [string]$InputDir,
    [string]$GebMembers,
    [string]$AgentDir,
    [switch]$Skills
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
    Write-Host "Or create a repo venv:" -ForegroundColor Yellow
    Write-Host "  py -m venv .venv"
    Write-Host "  .venv\Scripts\python -m pip install pandas openpyxl"
    exit 1
}
Write-Host "Using Python: $python" -ForegroundColor DarkGray

# Set rather than passed as a flag, so the run and the question below about
# where it wrote both read the same folder. Resolved against the folder the
# launcher was started from, before it moves to the repository; Combine keeps
# an absolute path as it is, where Join-Path in PowerShell 5.1 would not.
# Put back in `finally`: run from an open console, the variable would otherwise
# outlive the run and quietly redirect the next one.
$previousOutDir = $env:CPLAN_OUT_DIR
if ($OutDir) { $env:CPLAN_OUT_DIR = [System.IO.Path]::GetFullPath([System.IO.Path]::Combine((Get-Location).Path, $OutDir)) }

Push-Location $root
$env:PYTHONPATH = "."
try {
    $args = @("pipeline\scripts\build_agent_pack.py")
    # -Year is [int], so an omitted switch arrives as 0 rather than $null.
    if ($All) { $args += "--all" }
    if ($Year -gt 0) { $args += @("--year", $Year) }
    if ($From) { $args += @("--from", $From) }
    if ($To) { $args += @("--to", $To) }
    if ($InputDir) { $args += @("--input-dir", $InputDir) }
    if ($GebMembers) { $args += @("--geb-members", $GebMembers) }
    if ($AgentDir) { $args += @("--agent-dir", $AgentDir) }
    if ($Skills) { $args += "--skills" }

    Write-Host "== CPLAN agent pack: CSV -> .txt + .csv ==" -ForegroundColor Cyan
    & $python @args
    $code = $LASTEXITCODE
    # 3 says the pack was built and only the agent's folder was not written.
    # Thrown as an error it would collect the advice below, which is about a
    # missing export -- true of a failed run, and a wrong place to look for
    # this one.
    if ($code -eq 3) {
        Write-Host "The pack was built. Only the agent folder was not written - the reason is above." -ForegroundColor Yellow
    }
    elseif ($code -ne 0) { throw "build_agent_pack failed (exit code $code)" }

    # Open the folder the operator acts on: the files to paste and the answer
    # key. The knowledge folder needs nothing done to it.
    #
    # The destination is asked for rather than rebuilt here. It is OneDrive
    # when that folder exists and the checkout otherwise, and a launcher
    # carrying its own copy of that rule is a launcher that opens the folder
    # the run did not write to -- silently, and looking entirely correct.
    if (-not $NoOpen) {
        $written = (& $python -c "from pipeline.scripts.build_agent_pack import resolve_builder_output_dir; print(resolve_builder_output_dir())" |
            Select-Object -Last 1).Trim()
        if (Test-Path $written) {
            Write-Host "Opening $written" -ForegroundColor Green
            Start-Process $written
        }
    }
    # Carried out of the run rather than dropped: a mirror that did not happen
    # is the one thing here a caller downstream would want to see.
    exit $code
}
catch {
    Write-Host "`nERROR: $_" -ForegroundColor Red
    Write-Host "If it says 'no input files found', the Power Automate export hasn't landed in" -ForegroundColor Yellow
    Write-Host "OneDrive yet, or the files are still cloud-only placeholders (right-click the" -ForegroundColor Yellow
    Write-Host "Input folder -> 'Always keep on this device'). You can also point it at a" -ForegroundColor Yellow
    Write-Host "folder of CSVs directly:  .\agentpack.ps1 -InputDir C:\path\to\csv" -ForegroundColor Yellow
    exit 1
}
finally {
    $env:CPLAN_OUT_DIR = $previousOutDir
    Pop-Location
}
