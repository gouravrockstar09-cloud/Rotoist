# Rotoist M2 — headless acceptance run (Nuke 17.1).  Run AFTER scripts\install_rotoist.ps1:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m2\run_acceptance.ps1
# Steps: wipe job cache/out -> Nuke headless suite (20 checks) -> resume test (2 phases) -> IoU verification
#        -> optional GUI installed test (-Gui) -> isolation check (-AllowPlanned).
param(
    [string]$ProgramRoot = '',
    [switch]$Gui
)
$ErrorActionPreference = 'Stop'
if (-not $ProgramRoot) { $ProgramRoot = (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) }
$root = $ProgramRoot -replace '\\', '/'
$nuke = 'C:\Program Files\Nuke17.1v2\Nuke17.1.exe'
$py = Join-Path $ProgramRoot 'tools\refenv\Scripts\python.exe'
$m2 = Join-Path $ProgramRoot 'cache\Rotoist\m2'

if (Test-Path (Join-Path $ProgramRoot 'cache\Rotoist\jobs')) { Remove-Item (Join-Path $ProgramRoot 'cache\Rotoist\jobs') -Recurse -Force }
foreach ($d in 'out', 'verify_tmp') { $p = Join-Path $m2 $d; if (Test-Path $p) { Remove-Item $p -Recurse -Force } }

# what a freshly launched Nuke inherits from the user environment
$env:OFX_PLUGIN_PATH = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')

function Run-Nuke([string]$script, [int]$timeoutSec, [string]$tag) {
    $p = Start-Process -FilePath $nuke -ArgumentList '-t', $script -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $m2 "$tag.stdout.txt") -RedirectStandardError (Join-Path $m2 "$tag.stderr.txt")
    if (-not $p.WaitForExit($timeoutSec * 1000)) { $p.Kill(); throw "Nuke timed out: $tag" }
}

Run-Nuke (Join-Path $PSScriptRoot 'nuke_m2_tests.py') 420 'accept_suite'
$suite = Get-Content (Join-Path $ProgramRoot 'cache\Rotoist\m2\nuke_m2_tests.result.txt') -Encoding UTF8
if ($suite[0] -ne 'PASS') { $suite | Write-Host; throw 'M2 Nuke headless suite FAILED' }
Write-Host ("[m2] headless suite: " + $suite[0])

foreach ($ph in '1', '2') {
    $env:ROTOIST_RESUME_PHASE = $ph
    Run-Nuke (Join-Path $PSScriptRoot 'nuke_m2_resume.py') 180 "accept_resume_$ph"
    $log = Get-Content (Join-Path $m2 "nuke_m2_resume_phase$ph.log") -Encoding UTF8
    if ($ph -eq '2' -and -not ($log -match 'RESUME_TEST: PASS')) { $log | Write-Host; throw 'M2 resume test FAILED' }
}
Write-Host '[m2] resume test: PASS'

& $py (Join-Path $PSScriptRoot 'verify_m2.py')
if ($LASTEXITCODE -ne 0) { throw 'M2 output verification FAILED' }

if ($Gui) {
    $gp = Start-Process -FilePath $nuke -ArgumentList (Join-Path $PSScriptRoot 'nuke_gui_installed_test.py') -PassThru `
        -RedirectStandardOutput (Join-Path $m2 'accept_gui.stdout.txt') -RedirectStandardError (Join-Path $m2 'accept_gui.stderr.txt')
    if (-not $gp.WaitForExit(200000)) { $gp.Kill(); throw 'GUI test timed out' }
    $g = Get-Content (Join-Path $m2 'gui_installed_test.result.txt') -Encoding UTF8
    if ($g[0] -ne 'PASS') { $g | Write-Host; throw 'M2 GUI installed test FAILED' }
    Write-Host '[m2] GUI installed test: PASS'
}

& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ProgramRoot 'scripts\verify_isolation.ps1') -AllowPlanned
if ($LASTEXITCODE -ne 0) { throw 'isolation check FAILED' }
Write-Host '[m2] acceptance run complete: PASS'
