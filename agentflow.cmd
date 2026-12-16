@echo off
REM Double-clickable launcher: prepares the agent pack flow for the flow factory.
REM Pass-through args, e.g.:  agentflow.cmd -Live   /   agentflow.cmd -Compare
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0agentflow.ps1" %*
echo.
pause
