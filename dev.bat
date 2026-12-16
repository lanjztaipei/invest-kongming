@echo off
setlocal

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\dev.ps1" %*
set "EXIT_CODE=%ERRORLEVEL%"

if not "%EXIT_CODE%"=="0" (
    echo.
    echo [dev.bat] Startup failed with exit code %EXIT_CODE%.
    pause
)

exit /b %EXIT_CODE%
