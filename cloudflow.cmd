@echo off
REM Double-clickable launcher: prepares the Week Ahead flow for the flow factory.
REM Pass-through args, e.g.:  cloudflow.cmd -Live   /   cloudflow.cmd -Compare
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0cloudflow.ps1" %*
echo.
pause
