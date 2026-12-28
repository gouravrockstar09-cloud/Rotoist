# Rotoist M3 — headless acceptance run (Nuke 17.1): multi-object, cutout (+CK despill), post ops, OCIO, bake-off.
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m3\run_acceptance.ps1
# Steps: fixtures -> wipe job cache + m3/out -> Nuke headless suite (14 checks, VRAM peak sampled)
#        -> verify_m3.py -> quality bake-off -> isolation check (-AllowPlanned).
param([string]$ProgramRoot = '', [switch]$SkipBakeoff)
$ErrorActionPreference = 'Stop'
if (-not $ProgramRoot) { $ProgramRoot = (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) }
$nuke = 'C:\Program Files\Nuke17.1v2\Nuke17.1.exe'
$py = Join-Path $ProgramRoot 'tools\refenv\Scripts\python.exe'
$ckBackend = if ($env:ROTOIST_CK_BACKEND) { $env:ROTOIST_CK_BACKEND } else {
    $cands = @((Join-Path $ProgramRoot 'third_party\CorridorKey2.0'), (Join-Path (Split-Path $ProgramRoot -Parent) 'CorridorKey\CorridorKey2.0'))
    $hit = $cands | Where-Object { Test-Path -LiteralPath (Join-Path $_ 'corridorkey\runtime.py') } | Select-Object -First 1
    if ($hit) { $hit } else { $cands[0] }
}
$ckpy = Join-Path $ckBackend '_conda\envs\corridorkey\python.exe'
if (-not (Test-Path -LiteralPath $ckpy)) { $ckpy = Join-Path $ckBackend '_conda\envs\corridorkey\Scripts\python.exe' }
$m3 = Join-Path $ProgramRoot 'cache\Rotoist\m3'

$env:OFX_PLUGIN_PATH = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'

# fixtures: dual-subject plate (cv2/EXR via CK conda python), post masks + ACEScct plate
& $ckpy (Join-Path $ProgramRoot 'tools\m3\make_dual_fixture.py')
& $py (Join-Path $PSScriptRoot 'make_post_fixture.py')
if ($LASTEXITCODE -ne 0) { throw 'fixture preparation failed' }

if (Test-Path (Join-Path $ProgramRoot 'cache\Rotoist\jobs')) { Remove-Item (Join-Path $ProgramRoot 'cache\Rotoist\jobs') -Recurse -Force }
foreach ($d in 'out', 'verify_tmp') { $p = Join-Path $m3 $d; if (Test-Path $p) { Remove-Item $p -Recurse -Force } }

$t0 = Get-Date
$p = Start-Process -FilePath $nuke -ArgumentList '-t', (Join-Path $PSScriptRoot 'nuke_m3_tests.py') -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $m3 'tests_stdout.txt') -RedirectStandardError (Join-Path $m3 'tests_stderr.txt')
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
Write-Host "[m3] $peakLine"
Set-Content -Path (Join-Path $m3 'vram_peak.txt') -Value $peakLine -Encoding UTF8

$res = Get-Content (Join-Path $m3 'nuke_m3_tests.result.txt') -Encoding UTF8
if ($res[0] -ne 'PASS') { $res | Write-Host; throw 'M3 Nuke headless suite FAILED' }
Write-Host "[m3] Nuke headless suite: PASS ($($res.Count - 1) checks)"

& $py (Join-Path $PSScriptRoot 'verify_m3.py')
if ($LASTEXITCODE -ne 0) { throw 'M3 verification FAILED' }

if (-not $SkipBakeoff) {
    & $py (Join-Path $PSScriptRoot 'bakeoff.py')
    if ($LASTEXITCODE -ne 0) { throw 'M3 bake-off FAILED' }
}

& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ProgramRoot 'scripts\verify_isolation.ps1') -AllowPlanned
if ($LASTEXITCODE -ne 0) { throw 'isolation check FAILED' }
Write-Host '[m3] acceptance run complete: PASS'
