# Rotoist M5 + polish acceptance run:
#   1 planner unit -> 2 CLI combine / analysis helper / selector backend / progress unit
#   -> 3 Nuke headless M5 suite (VRAM sampled) -> 4 Nuke headless polish suite (Create Reads, resume, auto-probe, refine)
#   -> 5 verify_m5 -> 6 clean install/uninstall -> 7 GUI selector + Progress tab + chroma/frame tests -> 8 isolation check.
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m5\run_acceptance.ps1 [-OfxDir <root>/dist/ofx] [-SkipGui]
param([string]$ProgramRoot = '', [string]$OfxDir = '', [switch]$SkipGui)
$ErrorActionPreference = 'Stop'
if (-not $ProgramRoot) { $ProgramRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent }
$ProgramRoot = (Resolve-Path -LiteralPath $ProgramRoot).Path.TrimEnd('\')
$py = Join-Path $ProgramRoot 'tools\refenv\Scripts\python.exe'
$nuke = 'C:\Program Files\Nuke17.1v2\Nuke17.1.exe'
$m5 = Join-Path $ProgramRoot 'cache\Rotoist\m5'
New-Item -ItemType Directory -Force -Path $m5 | Out-Null
if (-not $OfxDir) { $OfxDir = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User') }
$env:OFX_PLUGIN_PATH = $OfxDir
$env:PYTHONIOENCODING = 'utf-8'

Write-Host '[m5] 1/8 planner unit tests'
& $py (Join-Path $ProgramRoot 'scripts\m5\test_plan.py') | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { throw 'planner tests FAILED' }

Write-Host '[m5] 2/8 CLI combine-mattes, analysis helper, selector backend, polish unit tests'
& $py (Join-Path $ProgramRoot 'scripts\m5\test_combine.py') | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { throw 'combine tests FAILED' }
& $py (Join-Path $ProgramRoot 'scripts\m5\test_analysis.py') | Select-Object -Last 18 | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { throw 'analysis helper tests FAILED' }
& $py (Join-Path $ProgramRoot 'scripts\m5\test_selector_backend.py') | Select-Object -Last 22 | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { throw 'selector backend tests FAILED' }
& $py (Join-Path $ProgramRoot 'scripts\m5\test_progress.py') | Select-Object -Last 30 | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { throw 'polish unit tests FAILED' }

Write-Host '[m5] 2b/8 offline updater regression (Rotoist-Update -Check / apply / preserve / rollback)'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ProgramRoot 'scripts\m5\test_updater_offline.ps1') | Select-Object -Last 8 | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { throw 'offline updater regression FAILED' }

Write-Host "[m5] 3/8 Nuke headless M5 suite (OFX_PLUGIN_PATH=$OfxDir; VRAM sampled)"
$t0 = Get-Date
$p = Start-Process -FilePath $nuke -ArgumentList '-t', (Join-Path $ProgramRoot 'scripts\m5\nuke_m5_tests.py') -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $m5 'tests_stdout.txt') -RedirectStandardError (Join-Path $m5 'tests_stderr.txt')
$peak = 0; $peakT = 0
while (-not $p.HasExited) {
    if ($p.WaitForExit(700)) { break }
    $q = nvidia-smi --query-gpu=memory.used --format=csv,noheader,nounits 2>$null
    $v = 0
    if ($q) { try { $v = [int]($q | Select-Object -First 1) } catch { } }
    if ($v -gt $peak) { $peak = $v; $peakT = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1) }
}
if (-not $p.HasExited) { $p.Kill(); throw 'Nuke M5 suite timed out' }
$elapsed = [math]::Round(((Get-Date) - $t0).TotalSeconds, 1)
$peakLine = "observed peak GPU memory ${peak} MiB at ${peakT}s (includes desktop apps/user Nuke); suite wall time ${elapsed}s"
Write-Host "[m5] $peakLine"
Set-Content -Path (Join-Path $m5 'vram_peak.txt') -Value $peakLine -Encoding UTF8
$log = Join-Path $m5 'nuke_m5_tests.log'
if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Encoding UTF8 | ForEach-Object { Write-Host $_ } }
$res = Get-Content (Join-Path $m5 'nuke_m5_tests.result.txt') -Encoding UTF8 -ErrorAction SilentlyContinue
if (-not $res -or $res[0] -ne 'PASS') { throw 'Nuke headless M5 suite FAILED' }
Write-Host "[m5] Nuke headless M5 suite: PASS ($($res.Count - 1) checks)"

Write-Host '[m5] 4/8 Nuke headless polish suite (Create Reads root/repeatable/pixel, resume, auto-probe, refine)'
Remove-Item (Join-Path $m5 'nuke_polish_tests.result.txt') -ErrorAction SilentlyContinue
$p2 = Start-Process -FilePath $nuke -ArgumentList '-t', (Join-Path $ProgramRoot 'scripts\m5\nuke_polish_tests.py') -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput (Join-Path $m5 'polish_stdout.txt') -RedirectStandardError (Join-Path $m5 'polish_stderr.txt')
if (-not $p2.WaitForExit(480000)) { $p2.Kill(); throw 'Nuke polish suite timed out' }
$plog = Join-Path $m5 'nuke_polish_tests.log'
if (Test-Path -LiteralPath $plog) { Get-Content -LiteralPath $plog -Encoding UTF8 | ForEach-Object { Write-Host $_ } }
$pres = Get-Content (Join-Path $m5 'nuke_polish_tests.result.txt') -Encoding UTF8 -ErrorAction SilentlyContinue
if (-not $pres -or $pres[0] -ne 'PASS') { throw 'Nuke polish suite FAILED' }
Write-Host "[m5] Nuke polish suite: PASS ($($pres.Count - 1) checks)"

Write-Host '[m5] 5/8 verify_m5.py (pixels / layouts / GT quality)'
& $py (Join-Path $ProgramRoot 'scripts\m5\verify_m5.py') | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { throw 'verify_m5 FAILED' }

Write-Host '[m5] 6/8 clean install / update / uninstall test (temp .nuke + env restored)'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ProgramRoot 'scripts\m4\clean_install_test.ps1') | Select-Object -Last 24 | ForEach-Object { Write-Host $_ }
$cleanRes = Get-Content (Join-Path $ProgramRoot 'cache\Rotoist\m4\clean_install_test.result.txt') -Encoding UTF8 -TotalCount 1
if ($cleanRes -ne 'PASS') { throw 'clean install/uninstall test FAILED' }
Write-Host '[m5] clean install/uninstall: PASS'

if (-not $SkipGui) {
    $guiTests = @(
        @{ Script = 'nuke_gui_selector_test.py'; Log = 'gui_selector_test.log'; Res = 'gui_selector_test.result.txt'; Label = 'GUI selector + zoom/refine'; Timeout = 300000 },
        @{ Script = 'nuke_gui_bake_monitor_test.py'; Log = 'gui_bake_monitor_test.log'; Res = 'gui_bake_monitor_test.result.txt'; Label = 'GUI Progress tab + Viewer'; Timeout = 300000 },
        @{ Script = 'nuke_gui_chroma_frame_test.py'; Log = 'gui_chroma_frame_test.log'; Res = 'gui_chroma_frame_test.result.txt'; Label = 'GUI chroma prompt + Viewer frame'; Timeout = 300000 },
        @{ Script = 'nuke_gui_completion_error_test.py'; Log = 'gui_completion_error_test.log'; Res = 'gui_completion_error_test.result.txt'; Label = 'GUI bake completion with Viewer open'; Timeout = 300000 }
    )
    $gi = 0
    foreach ($gt in $guiTests) {
        $gi++
        Write-Host ("[m5] 7/8 GUI test {0}/{1}: {2} (real Nuke GUI; test helper processes cleaned)" -f $gi, $guiTests.Count, $gt.Label)
        $existing = @(Get-CimInstance Win32_Process -Filter "Name='Nuke17.1.exe'" | ForEach-Object { $_.ProcessId })
        Remove-Item (Join-Path $m5 $gt.Log), (Join-Path $m5 $gt.Res) -ErrorAction SilentlyContinue
        $g0 = Get-Date
        $gp = Start-Process -FilePath $nuke -ArgumentList (Join-Path $ProgramRoot ('scripts\m5\' + $gt.Script)) -PassThru `
            -RedirectStandardOutput (Join-Path $m5 'gui_stdout.txt') -RedirectStandardError (Join-Path $m5 'gui_stderr.txt')
        if (-not $gp.WaitForExit($gt.Timeout)) { $gp.Kill(); throw ("GUI test timed out: " + $gt.Script) }
        Start-Sleep -Milliseconds 800
        $gl = Join-Path $m5 $gt.Log
        if (Test-Path -LiteralPath $gl) { Get-Content -LiteralPath $gl -Encoding UTF8 | ForEach-Object { Write-Host $_ } }
        $gres = Get-Content (Join-Path $m5 $gt.Res) -Encoding UTF8 -ErrorAction SilentlyContinue
        Get-CimInstance Win32_Process -Filter "Name='Nuke17.1.exe'" | Where-Object { $existing -notcontains $_.ProcessId -and $_.CommandLine -match 'disablesessiontracking' } | ForEach-Object {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
        if (-not $gres -or $gres[0] -ne 'PASS') { throw ("GUI test FAILED: " + $gt.Script) }
        Write-Host ("[m5] {0}: PASS ({1} checks, {2:N1} s)" -f $gt.Label, ($gres.Count - 1), ((Get-Date) - $g0).TotalSeconds)
    }
} else {
    Write-Host '[m5] 7/8 GUI selector + Progress tab + chroma/frame tests skipped (-SkipGui)'
}

Write-Host '[m5] 8/8 isolation check'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $ProgramRoot 'scripts\verify_isolation.ps1') -AllowPlanned | Select-Object -Last 1 | ForEach-Object { Write-Host $_ }
if ($LASTEXITCODE -ne 0) { throw 'isolation check FAILED' }
Write-Host '[m5] acceptance run complete: PASS'
