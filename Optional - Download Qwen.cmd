@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Optional local model for Open World Simulator
pushd "%~dp0" || goto missing
if not exist "windows\download.ps1" goto missing
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -ExecutionPolicy Bypass -File ".\windows\download.ps1"
set "result=%errorlevel%"
popd
pause
exit /b %result%

:missing
echo Extract the entire ZIP before running this optional helper.
pause
exit /b 1
