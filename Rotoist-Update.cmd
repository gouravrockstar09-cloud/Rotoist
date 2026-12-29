@echo off
setlocal EnableExtensions
title Rotoist Update
rem ---------------------------------------------------------------------------
rem  Rotoist updater launcher (Windows + Foundry Nuke 17.1).
rem  Checks GitHub main commit + latest release checksums and updates an
rem  existing standalone install in place (preserves models, cache, CorridorKey).
rem  Flags: -Check (report only), -Yes (no prompt), -Dir <folder>, -NoPause, -Help.
rem  In a repo checkout (.git present) the local scripts\bootstrap_rotoist.ps1 is
rem  used; standalone installs / downloaded copies fetch the latest bootstrap
rem  from GitHub main and run it with -Update.
rem ---------------------------------------------------------------------------
set "HERE=%~dp0"
set "ACTION=%*"
set "NEED_UPDATE=1"
if "%ACTION%"=="" (
  set "ACTION=-Update"
  set "NEED_UPDATE=0"
)
for %%A in (%*) do (
  if /i "%%~A"=="-Update" set "NEED_UPDATE=0"
  if /i "%%~A"=="/Update" set "NEED_UPDATE=0"
  if /i "%%~A"=="-Check" set "NEED_UPDATE=0"
  if /i "%%~A"=="/Check" set "NEED_UPDATE=0"
  if /i "%%~A"=="-Help" set "NEED_UPDATE=0"
  if /i "%%~A"=="/Help" set "NEED_UPDATE=0"
  if /i "%%~A"=="-H" set "NEED_UPDATE=0"
  if /i "%%~A"=="-?" set "NEED_UPDATE=0"
)
if "%NEED_UPDATE%"=="1" set "ACTION=-Update %ACTION%"
set "BOOTSTRAP=%HERE%scripts\bootstrap_rotoist.ps1"

if defined ROTOIST_BOOTSTRAP if exist "%ROTOIST_BOOTSTRAP%" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROTOIST_BOOTSTRAP%" %ACTION%
  exit /b %ERRORLEVEL%
)
if exist "%HERE%.git" if exist "%BOOTSTRAP%" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%BOOTSTRAP%" %ACTION%
  exit /b %ERRORLEVEL%
)

echo [Rotoist] Downloading updater script from GitHub ...
set "BS=%TEMP%\Rotoist-update-bootstrap.ps1"
curl.exe -fL --retry 3 --connect-timeout 20 -o "%BS%" "https://raw.githubusercontent.com/gouravrockstar09-cloud/Rotoist/main/scripts/bootstrap_rotoist.ps1"
if errorlevel 1 (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; try { [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; Invoke-WebRequest -UseBasicParsing -Uri 'https://raw.githubusercontent.com/gouravrockstar09-cloud/Rotoist/main/scripts/bootstrap_rotoist.ps1' -OutFile $env:BS -TimeoutSec 120 } catch { Write-Host ('[Rotoist] download failed: ' + $_.Exception.Message); exit 1 }"
)
if not exist "%BS%" (
  echo [Rotoist] ERROR: could not download the updater script. Check your internet connection and try again.
  if /i not "%ROTOIST_NOPAUSE%"=="1" pause
  exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%BS%" %ACTION%
exit /b %ERRORLEVEL%
