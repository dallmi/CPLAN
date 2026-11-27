@echo off
REM Double-clickable launcher for the CPLAN coming-up page.
REM Runs comingup.ps1 with the execution policy bypassed, so it works on a
REM locked-down corp machine where double-clicking a .ps1 only opens the editor.
REM Pass-through args, e.g.:  comingup.cmd -NoOpen   /   comingup.cmd -Today 2026-12-02
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0comingup.ps1" %*
echo.
pause
