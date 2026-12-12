@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Open World Simulator
pushd "%~dp0" || goto missing
if not exist "windows\launch.ps1" goto missing
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File ".\windows\launch.ps1"
if errorlevel 1 goto failed
popd
exit /b 0

:missing
echo Extract ALL files from the ZIP into a folder, then double-click Start Simulator there.
pause
exit /b 1

:failed
echo.
echo If Windows blocked PowerShell, follow your device policy or use the manual steps in README.md.
pause
popd
exit /b 1
