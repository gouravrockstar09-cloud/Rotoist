# Rotoist M2.5 — headless acceptance run (Nuke 17.1): CorridorKey refiner + green-screen mode.
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m25\run_acceptance.ps1
# Steps: wipe job cache + m25 outputs -> Nuke headless suite (11 checks, VRAM peak sampled via nvidia-smi)
#        -> analytic-GT verification / A-B vs ViTMatte -> isolation check (-AllowPlanned).
param([string]$ProgramRoot = '')
$ErrorActionPreference = 'Stop'
if (-not $ProgramRoot) { $ProgramRoot = (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) }
$nuke = 'C:\Program Files\Nuke17.1v2\Nuke17.1.exe'
$py = Join-Path $ProgramRoot 'tools\refenv\Scripts\python.exe'
$m25 = Join-Path $ProgramRoot 'cache\Rotoist\m25'

if (Test-Path (Join-Path $ProgramRoot 'cache\Rotoist\jobs')) { Remove-Item (Join-Path $ProgramRoot 'cache\Rotoist\jobs') -Recurse -Force }
foreach ($d in 'out', 'verify_tmp') { $p = Join-Path $m25 $d; if (Test-Path $p) { Remove-Item $p -Recurse -Force } }

$env:OFX_PLUGIN_PATH = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'

$t0 = Get-Date
$p = Start-Process -FilePath $nuke -ArgumentList '-t', (Join-Path $PSScriptRoot 'nuke_m25_tests.py') -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $m25 'tests_stdout.txt') -RedirectStandardError (Join-Path $m25 'tests_stderr.txt')
$peak = 0; $peakT = 0
while (-not $p.HasExited) {
    if ($p.WaitForExit(700)) { break }
    $q = nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits 2>$null
    $v = 0
    if ($q) { try { $v = [int]($q | Select-Object -First 1) } catch { } }
    if ($v -gt $peak) { $peak = $v; $peakT = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1) }
}
$elapsed = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1)
$peakLine = "observed peak GPU memory ${peak} MiB at ${peakT}s (includes desktop apps); suite wall time ${elapsed}s"
Write-Host "[m25] $peakLine"
Set-Content -Path (Join-Path $m25 'vram_peak.txt') -Value $peakLine -Encoding UTF8

$res = Get-Content (Join-Path $m25 'nuke_m25_tests.result.txt') -Encoding UTF8
if ($res[0] -ne 'PASS') { $res | Write-Host; throw 'M2.5 Nuke headless suite FAILED' }
Write-Host "[m25] Nuke headless suite: PASS ($($res.Count - 1) checks)"

& $py (Join-Path $PSScriptRoot 'verify_m25.py')
if ($LASTEXITCODE -ne 0) { throw 'M2.5 verification FAILED' }

& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ProgramRoot 'scripts\verify_isolation.ps1') -AllowPlanned
if ($LASTEXITCODE -ne 0) { throw 'isolation check FAILED' }
Write-Host '[m25] acceptance run complete: PASS'
