# Offline regression test for Rotoist-Update / bootstrap -Update (-Check, apply, preserve, rollback).
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m5\test_updater_offline.ps1
# Requires: no running Nuke (the updater refuses to replace locked engine DLLs while Nuke is open).
param([switch]$Keep)
$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$repo = (Resolve-Path -LiteralPath $repo).Path.TrimEnd('\')
$root = Join-Path $env:TEMP ('rotoist_updater_test_' + $PID)
$log = Join-Path $repo 'cache\Rotoist\m5\updater_offline.log'
$resultFile = Join-Path $repo 'cache\Rotoist\m5\updater_offline.result.txt'
New-Item -ItemType Directory -Force -Path (Split-Path $log -Parent) | Out-Null
$lines = New-Object System.Collections.Generic.List[string]
$checks = New-Object System.Collections.Generic.List[object]
function Log([string]$m) { $lines.Add([string]$m); Write-Host "[updater-test] $m" }
function Check([string]$name, [bool]$ok, [string]$detail = '') {
    $checks.Add([pscustomobject]@{ name = $name; ok = $ok; detail = $detail })
    $tag = if ($ok) { 'PASS' } else { 'FAIL' }
    $line = "  [$tag] $name"
    if ($detail) { $line += " - $detail" }
    Log $line
}

function Copy-MinimalSource([string]$dst) {
    $dirs = 'nuke', 'engine', 'scripts', 'config', 'docs', 'licenses', 'examples'
    foreach ($d in $dirs) {
        if (Test-Path -LiteralPath (Join-Path $repo $d)) { Copy-Item -LiteralPath (Join-Path $repo $d) -Destination (Join-Path $dst $d) -Recurse -Force }
    }
    foreach ($f in 'README.md', 'LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md', 'install.cmd', 'Rotoist-Update.cmd') {
        if (Test-Path -LiteralPath (Join-Path $repo $f)) { Copy-Item -LiteralPath (Join-Path $repo $f) -Destination (Join-Path $dst $f) -Force }
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $dst 'models'), (Join-Path $dst 'tools') | Out-Null
    Copy-Item -LiteralPath (Join-Path $repo 'models\manifest.json') -Destination (Join-Path $dst 'models\manifest.json') -Force
    foreach ($f in 'fetch_models.py', 'requirements-runtime.txt') {
        if (Test-Path -LiteralPath (Join-Path $repo "tools\$f")) { Copy-Item -LiteralPath (Join-Path $repo "tools\$f") -Destination (Join-Path $dst "tools\$f") -Force }
    }
}
function New-OldInstall([string]$install, [string]$markerOld) {
    New-Item -ItemType Directory -Force -Path $install | Out-Null
    Copy-MinimalSource $install
    $oldBundleWin = Join-Path $install 'dist\ofx\Rotoist.ofx.bundle\Contents\Win64'
    New-Item -ItemType Directory -Force -Path $oldBundleWin, (Join-Path $install 'cache\setup\markers') | Out-Null
    Set-Content -LiteralPath (Join-Path $oldBundleWin 'Rotoist.ofx') -Value $markerOld -Encoding ASCII
    Set-Content -LiteralPath (Join-Path $oldBundleWin 'rotoist_cli.exe') -Value ($markerOld + '-cli') -Encoding ASCII
    Set-Content -LiteralPath (Join-Path $install 'cache\setup\markers\repo.commit') -Value 'oldcommit' -Encoding ASCII
    Set-Content -LiteralPath (Join-Path $install 'cache\setup\markers\bundle.sha256') -Value 'oldbundle' -Encoding ASCII
    $reqHash = (Get-FileHash -LiteralPath (Join-Path $install 'tools\requirements-runtime.txt') -Algorithm SHA256).Hash.ToLowerInvariant()
    New-Item -ItemType Directory -Force -Path (Join-Path $install 'tools\refenv') | Out-Null
    Set-Content -LiteralPath (Join-Path $install 'tools\refenv\.rotoist-runtime.sha256') -Value $reqHash -Encoding ASCII
    # sentinels that must survive an update untouched
    New-Item -ItemType Directory -Force -Path (Join-Path $install 'cache\project'), (Join-Path $install 'third_party\CorridorKey2.0') | Out-Null
    Set-Content -LiteralPath (Join-Path $install 'cache\project\keep.txt') -Value 'keep-cache' -Encoding ASCII
    Set-Content -LiteralPath (Join-Path $install 'third_party\CorridorKey2.0\keep.txt') -Value 'keep-ck' -Encoding ASCII
    Set-Content -LiteralPath (Join-Path $install 'models\keep.txt') -Value 'keep-model' -Encoding ASCII
}

$ofxBackup = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
$result = 'FAIL'
try {
    $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -match '^Nuke' })
    if ($running.Count -gt 0) { throw "Close Nuke before running the updater offline test ($($running[0].ProcessName) is running)." }
    Log "offline updater regression test ($root)"
    $install = Join-Path $root 'install'
    $install2 = Join-Path $root 'install_rollback'
    $mockNuke = Join-Path $root 'nukeuser'
    $rel = Join-Path $root 'release'
    $relBad = Join-Path $root 'release_bad'
    $srcStage = Join-Path $root 'src'
    New-Item -ItemType Directory -Force -Path $mockNuke, $rel, $relBad, $srcStage | Out-Null
    New-OldInstall $install 'old-ofx'
    New-OldInstall $install2 'old-ofx-2'

    # new source archive (with a marker doc + updated Rotoist-Update.cmd)
    $newTop = Join-Path $srcStage 'Rotoist-main'
    Copy-MinimalSource $newTop
    Set-Content -LiteralPath (Join-Path $newTop 'docs\UPDATE_TEST_MARKER.txt') -Value 'updated-source-ok' -Encoding ASCII
    $srcZip = Join-Path $root 'Rotoist-source-main.zip'
    Push-Location $srcStage
    try { & tar.exe -a -c -f $srcZip 'Rotoist-main'; if ($LASTEXITCODE -ne 0) { throw 'tar source zip failed' } } finally { Pop-Location }

    # fake release: one bundle zip + checksums
    $bunStage = Join-Path $root 'bun_stage\dist\ofx\Rotoist.ofx.bundle\Contents\Win64'
    New-Item -ItemType Directory -Force -Path $bunStage | Out-Null
    Set-Content -LiteralPath (Join-Path $bunStage 'Rotoist.ofx') -Value 'new-ofx-content' -Encoding ASCII
    Set-Content -LiteralPath (Join-Path $bunStage 'rotoist_cli.exe') -Value 'new-cli-content' -Encoding ASCII
    Set-Content -LiteralPath (Join-Path $bunStage 'rotoist_ort.dll') -Value 'dummy-ort' -Encoding ASCII
    foreach ($di in 1..31) { Set-Content -LiteralPath (Join-Path $bunStage ("dummy{0:00}.dll" -f $di)) -Value 'dummy-dll' -Encoding ASCII }
    $bunZip = Join-Path $rel 'Rotoist-9.9.9-ofx-bundle.zip'
    Push-Location (Join-Path $root 'bun_stage')
    try { & tar.exe -a -c -f $bunZip 'dist'; if ($LASTEXITCODE -ne 0) { throw 'tar bundle zip failed' } } finally { Pop-Location }
    $bunHash = (Get-FileHash -LiteralPath $bunZip -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText((Join-Path $rel 'checksums.txt'), "$bunHash  Rotoist-9.9.9-ofx-bundle.zip`n", (New-Object System.Text.UTF8Encoding($false)))
    Copy-Item -LiteralPath $bunZip -Destination (Join-Path $relBad 'Rotoist-9.9.9-ofx-bundle.zip') -Force
    [IO.File]::WriteAllText((Join-Path $relBad 'checksums.txt'), ("0" * 64) + "  Rotoist-9.9.9-ofx-bundle.zip`n", (New-Object System.Text.UTF8Encoding($false)))

    $boot = Join-Path $repo 'scripts\bootstrap_rotoist.ps1'
    $srcHash = (Get-FileHash -LiteralPath $srcZip -Algorithm SHA256).Hash.ToLowerInvariant()

    # 1) -Check reports updates and changes nothing
    $o1 = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $boot -Update -Check -Dir $install -ReleaseDir $rel -RepoZip $srcZip -NukeUserDir $mockNuke 2>&1 | Out-String
    $rc1 = $LASTEXITCODE
    Check "U1 -Check lists source + bundle updates and does not mutate the install" ($rc1 -eq 0 -and $o1 -match 'Updates available' -and $o1 -match 'engine bundle' -and -not (Test-Path -LiteralPath (Join-Path $install 'docs\UPDATE_TEST_MARKER.txt')) -and (Get-Content -LiteralPath (Join-Path $install 'dist\ofx\Rotoist.ofx.bundle\Contents\Win64\Rotoist.ofx') -Raw).Trim() -eq 'old-ofx') ("rc=$rc1")

    # 2) apply update
    $o2 = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $boot -Update -Yes -NoPause -Dir $install -ReleaseDir $rel -RepoZip $srcZip -NukeUserDir $mockNuke -NukeDir 'C:\Program Files\Nuke17.1v2' 2>&1 | Out-String
    $rc2 = $LASTEXITCODE
    $newOfx = ''; try { $newOfx = (Get-Content -LiteralPath (Join-Path $install 'dist\ofx\Rotoist.ofx.bundle\Contents\Win64\Rotoist.ofx') -Raw).Trim() } catch { }
    $cfgPath = Join-Path $mockNuke 'Rotoist\rotoist_config.json'
    $cfgRoot = ''; try { $cfgRoot = [string]((Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json).program_root) } catch { }
    $markerCommit = ''; try { $markerCommit = (Get-Content -LiteralPath (Join-Path $install 'cache\setup\markers\repo.commit') -Raw).Trim() } catch { }
    $markerBundle = ''; try { $markerBundle = (Get-Content -LiteralPath (Join-Path $install 'cache\setup\markers\bundle.sha256') -Raw).Trim() } catch { }
    $kept = (Test-Path -LiteralPath (Join-Path $install 'cache\project\keep.txt')) -and (Test-Path -LiteralPath (Join-Path $install 'third_party\CorridorKey2.0\keep.txt')) -and (Test-Path -LiteralPath (Join-Path $install 'models\keep.txt'))
    Check "U2 apply copies source, replaces bundle, refreshes loader config and writes markers" ($rc2 -eq 0 -and (Test-Path -LiteralPath (Join-Path $install 'docs\UPDATE_TEST_MARKER.txt')) -and $newOfx -eq 'new-ofx-content' -and $cfgRoot.Replace('\','/') -eq $install.Replace('\','/') -and $markerCommit -eq $srcHash -and $markerBundle -eq $bunHash) ("rc=$rc2 ofx=$newOfx marker=$($markerCommit.Substring(0,[Math]::Min(12,$markerCommit.Length))) cfg=$cfgRoot")
    Check "U3 update preserves cache, models and CorridorKey folders" $kept ("cache/third_party/models sentinels kept=$kept")

    # 3) second -Check reports up to date
    $o3 = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $boot -Update -Check -Dir $install -ReleaseDir $rel -RepoZip $srcZip -NukeUserDir $mockNuke 2>&1 | Out-String
    Check "U4 second -Check reports up to date" ($LASTEXITCODE -eq 0 -and $o3 -match 'up to date') ("rc=$LASTEXITCODE")

    # 4) checksum mismatch rolls back the source/bundle changes
    $o4 = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $boot -Update -Yes -NoPause -Dir $install2 -ReleaseDir $relBad -RepoZip $srcZip -NukeUserDir $mockNuke -NukeDir 'C:\Program Files\Nuke17.1v2' 2>&1 | Out-String
    $rc4 = $LASTEXITCODE
    $roOfx = ''; try { $roOfx = (Get-Content -LiteralPath (Join-Path $install2 'dist\ofx\Rotoist.ofx.bundle\Contents\Win64\Rotoist.ofx') -Raw).Trim() } catch { }
    $roCommit = ''; try { $roCommit = (Get-Content -LiteralPath (Join-Path $install2 'cache\setup\markers\repo.commit') -Raw).Trim() } catch { }
    Check "U5 bad checksum aborts and rolls back source/bundle (marker absent, old bundle + old commit marker kept)" ($rc4 -ne 0 -and -not (Test-Path -LiteralPath (Join-Path $install2 'docs\UPDATE_TEST_MARKER.txt')) -and $roOfx -eq 'old-ofx-2' -and $roCommit -eq 'oldcommit') ("rc=$rc4 ofx=$roOfx commit=$roCommit")

    if (-not ($checks | Where-Object { -not $_.ok })) { $result = 'PASS' }
} catch {
    Log ("ERROR: " + $_.Exception.Message)
    $result = 'FAIL'
} finally {
    [Environment]::SetEnvironmentVariable('OFX_PLUGIN_PATH', $ofxBackup, 'User')
    $failed = @($checks | Where-Object { -not $_.ok }).Count
    Log ("== offline updater test: $result ($($checks.Count - $failed)/$($checks.Count)) ==")
    try {
        [IO.File]::WriteAllText($log, ($lines -join "`r`n") + "`r`n", (New-Object System.Text.UTF8Encoding($false)))
        $resLines = @($result) + @($checks | ForEach-Object { ("{0} {1} - {2}" -f $(if ($_.ok) { 'PASS' } else { 'FAIL' }), $_.name, $_.detail) })
        [IO.File]::WriteAllText($resultFile, ($resLines -join "`r`n") + "`r`n", (New-Object System.Text.UTF8Encoding($false)))
    } catch { }
    if (-not $Keep) { Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue }
}
if ($result -ne 'PASS') { exit 1 }
exit 0
