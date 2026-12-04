@echo off
REM Double-clickable date check: the formats the export writes its dates in,
REM how many carry a time, values the pipeline cannot read, and which clock
REM the start times are on. Read-only. Run it when the export has changed, or
REM when a time on the Week Ahead page looks wrong.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0dates.ps1" %*
echo.
pause
