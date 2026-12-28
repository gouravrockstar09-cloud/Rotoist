# Rotoist M4 - packaging acceptance run:
#   clean install/uninstall (temp .nuke) -> fetch_models tests + full manifest SHA-256 -> Nuke headless M4 suite
#   -> verify_m4.py -> isolation check (-AllowPlanned).
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m4\run_acceptance.ps1
param([string]$ProgramRoot = '')
$ErrorActionPreference = 'Stop'
if (-not $ProgramRoot) { $ProgramRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent }
$ProgramRoot = (Resolve-Path -LiteralPath $ProgramRoot).Path.TrimEnd('\')
$py = Join-Path $ProgramRoot 'tools\refenv\Scripts\python.exe'
$nuke = 'C:\Program Files\Nuke17.1v2\Nuke17.1.exe'
$m4 = Join-Path $ProgramRoot 'cache\Rotoist\m4'
New-Item -ItemType Directory -Force -Path $m4 | Out-Null
$env:OFX_PLUGIN_PATH = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
$env:PYTHONIOENCODING = 'utf-8'

Write-Host '[m4] 1/5 clean install / update / uninstall test (temp .nuke + env restored)'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'clean_install_test.ps1') | ForEach-Object { Write-Host $_ }
$cleanRes = Get-Content (Join-Path $m4 'clean_install_test.result.txt') -Encoding UTF8 -TotalCount 1
if ($cleanRes -ne 'PASS') { throw 'clean install/uninstall test FAILED' }
Write-Host '[m4] clean install/uninstall: PASS'

Write-Host '[m4] 2/5 fetch_models tests (local HTTP) + full manifest SHA-256 verify'
& $py (Join-Path $PSScriptRoot 'test_fetch_models.py') | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { throw 'fetch_models test FAILED' }
& $py (Join-Path $ProgramRoot 'tools\fetch_models.py') --verify --files all | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { throw 'manifest SHA-256 verification FAILED' }

Write-Host '[m4] 3/5 Nuke headless M4 suite (example .nk render, presets, version/diagnostics)'
$t0 = Get-Date
$p = Start-Process -FilePath $nuke -ArgumentList '-t', (Join-Path $PSScriptRoot 'nuke_m4_tests.py') -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $m4 'tests_stdout.txt') -RedirectStandardError (Join-Path $m4 'tests_stderr.txt')
if (-not $p.WaitForExit(300000)) { $p.Kill(); throw 'Nuke M4 suite timed out' }
$log = Join-Path $m4 'nuke_m4_tests.log'
if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Encoding UTF8 | ForEach-Object { Write-Host $_ } }
$nukeRes = if (Test-Path -LiteralPath (Join-Path $m4 'nuke_m4_tests.result.txt')) { Get-Content (Join-Path $m4 'nuke_m4_tests.result.txt') -Encoding UTF8 -TotalCount 1 } else { 'missing' }
if ($nukeRes -ne 'PASS') { throw 'Nuke headless M4 suite FAILED' }
Write-Host ("[m4] Nuke headless M4 suite: PASS ({0:N1} s)" -f ((Get-Date) - $t0).TotalSeconds)

Write-Host '[m4] 4/5 verify_m4.py'
& $py (Join-Path $PSScriptRoot 'verify_m4.py')
if ($LASTEXITCODE -ne 0) { throw 'verify_m4 FAILED' }

Write-Host '[m4] 5/5 isolation check'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ProgramRoot 'scripts\verify_isolation.ps1') -AllowPlanned
if ($LASTEXITCODE -ne 0) { throw 'isolation check FAILED' }
Write-Host '[m4] acceptance run complete: PASS'
