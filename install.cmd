@echo off
setlocal EnableExtensions
title Rotoist Setup
rem ---------------------------------------------------------------------------
rem  Rotoist one-command installer launcher (Windows + Foundry Nuke 17.1).
rem  In a repo checkout: runs scripts\bootstrap_rotoist.ps1 next to this file.
rem  Standalone (Rotoist-Setup.cmd downloaded from GitHub Releases): fetches
rem  scripts\bootstrap_rotoist.ps1 from GitHub main and runs it; the bootstrap
rem  downloads the repo and every dependency except Nuke itself.
rem  Runs as a normal user (no admin required). Flags: see -Help.
rem ---------------------------------------------------------------------------
set "HERE=%~dp0"
set "BOOTSTRAP=%HERE%scripts\bootstrap_rotoist.ps1"
if exist "%BOOTSTRAP%" goto :run_local
if defined ROTOIST_BOOTSTRAP if exist "%ROTOIST_BOOTSTRAP%" (
  set "BS=%ROTOIST_BOOTSTRAP%"
  goto :run_bs
)

echo [Rotoist] Downloading setup script from GitHub ...
set "BS=%TEMP%\Rotoist-bootstrap.ps1"
curl.exe -fL --retry 3 --connect-timeout 20 -o "%BS%" "https://raw.githubusercontent.com/gouravrockstar09-cloud/Rotoist/main/scripts/bootstrap_rotoist.ps1"
if errorlevel 1 (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/gouravrockstar09-cloud/Rotoist/main/scripts/bootstrap_rotoist.ps1' -OutFile $env:BS -TimeoutSec 120 } catch { Write-Host ('[Rotoist] download failed: ' + $_.Exception.Message); exit 1 }"
)
if not exist "%BS%" (
  echo [Rotoist] ERROR: could not download the setup script. Check your internet connection and try again.
  if /i not "%ROTOIST_NOPAUSE%"=="1" pause
  exit /b 1
)
:run_bs
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%BS%" %*
set "RC=%ERRORLEVEL%"
exit /b %RC%

:run_local
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%BOOTSTRAP%" %*
set "RC=%ERRORLEVEL%"
exit /b %RC%
