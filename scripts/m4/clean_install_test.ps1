# Rotoist M4 - clean-machine install / idempotent re-install / OFX path migration / CommonFiles / uninstall test.
# Runs against a temporary NukeUserDir and temporary Common OFX folder; snapshots and restores the real user
# OFX_PLUGIN_PATH at the end. Run:
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m4\clean_install_test.ps1
param([string]$ProgramRoot = '')
$ErrorActionPreference = 'Stop'
if (-not $ProgramRoot) { $ProgramRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent }
$ProgramRoot = (Resolve-Path -LiteralPath $ProgramRoot).Path.TrimEnd('\')
$m4 = Join-Path $ProgramRoot 'cache\Rotoist\m4'
$clean = Join-Path $m4 'clean'
$logPath = Join-Path $m4 'clean_install_test.log'
$resPath = Join-Path $m4 'clean_install_test.result.txt'
$install = Join-Path $ProgramRoot 'scripts\install_rotoist.ps1'
$uninstall = Join-Path $ProgramRoot 'scripts\uninstall_rotoist.ps1'
$ckCands = @(
    (Join-Path $ProgramRoot 'third_party\CorridorKey2.0'),
    (Join-Path (Split-Path $ProgramRoot -Parent) 'CorridorKey\CorridorKey2.0'),
    (Join-Path $env:USERPROFILE 'CorridorKey\CorridorKey2.0'),
    'C:\CorridorKey\CorridorKey2.0'
)
$ckReal = $ckCands | Where-Object { Test-Path -LiteralPath (Join-Path $_ 'corridorkey\runtime.py') } | Select-Object -First 1
if (-not $ckReal) { $ckReal = $ckCands[0] }
$wantOfx = (($ProgramRoot -replace '\\', '/') + '/dist/ofx')
New-Item -ItemType Directory -Force -Path $m4 | Out-Null
if (Test-Path -LiteralPath $clean) { Remove-Item -LiteralPath $clean -Recurse -Force }
New-Item -ItemType Directory -Force -Path $clean | Out-Null
$log = New-Object System.Collections.Generic.List[string]
$checks = New-Object System.Collections.Generic.List[object]

function Log([string]$s) {
    $log.Add($s)
    [IO.File]::WriteAllText($logPath, (($log -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))
    Write-Host $s
}
function Check([string]$name, [bool]$ok, [string]$detail = '') {
    $checks.Add([pscustomobject]@{ name = $name; ok = $ok; detail = $detail })
    Log("  [" + $(if ($ok) { 'PASS' } else { 'FAIL' }) + "] $name" + $(if ($detail) { " - $detail" } else { '' }))
}
function Fwd([string]$p) { return ($p -replace '\\', '/') }
function NormPath([string]$p) { return (($p -replace '/', '\').TrimEnd('\')).ToLowerInvariant() }
function Send-EnvChange {
    try {
        if (-not ('Rotoist.TestNative' -as [type])) {
            Add-Type -Namespace Rotoist -Name TestNative -MemberDefinition @'
[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);
'@
        }
        $res = [UIntPtr]::Zero
        [void][Rotoist.TestNative]::SendMessageTimeout([IntPtr]0xffff, 0x001A, [UIntPtr]::Zero, "Environment", 2, 5000, [ref]$res)
    } catch { }
}
function Set-UserOfx([string]$val) {
    [Environment]::SetEnvironmentVariable('OFX_PLUGIN_PATH', $val, 'User')
    Send-EnvChange
}
function Read-Utf8([string]$p) { return [IO.File]::ReadAllText($p, [Text.Encoding]::UTF8) }
function Write-Utf8([string]$p, [string]$t) { [IO.File]::WriteAllText($p, $t, (New-Object System.Text.UTF8Encoding($false))) }
function Run-Cmd([string]$script, [string[]]$cmdArgs) {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script @cmdArgs 2>&1 | Out-String
    return [pscustomobject]@{ code = $LASTEXITCODE; out = $out }
}

$origEnv = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
$baselineEnv = 'C:/Program Files/Common Files/OFX/Plugins'
$initCreated = $false; $customFile = ''; $nukeDir = ''; $commonDir = ''
try {
    # ---------------------------------------------------------------- 1. clean install (UserEnv + VerifyModels)
    Log '== C1. clean UserEnv install with -VerifyModels (temp .nuke, baseline OFX env) =='
    $nukeDir = Join-Path $clean 'user_nuke'
    New-Item -ItemType Directory -Force -Path $nukeDir | Out-Null
    $initPath = Join-Path $nukeDir 'init.py'
    $origInit = "import nuke`r`n# existing unrelated line - must be preserved`r`n# another line`r`n"
    Write-Utf8 $initPath $origInit
    $customFile = Join-Path $nukeDir 'custom_marker.txt'
    Write-Utf8 $customFile 'untouched Rotoist test marker'
    $customHash = (Get-FileHash -LiteralPath $customFile -Algorithm SHA256).Hash
    Set-UserOfx $baselineEnv

    $r = Run-Cmd $install @('-NukeUserDir', $nukeDir, '-VerifyModels')
    $loader = Join-Path $nukeDir 'Rotoist'
    Check 'C1 install exits 0' ($r.code -eq 0) "exit=$($r.code)"
    Check 'C1 output: doctor PASS + version 1.2.0' ($r.out -match 'installed version 1\.2\.0' -and $r.out -match 'doctor: PASS') ($r.out -split "`n" | Where-Object { $_ -match 'doctor:|installed version' } | Select-Object -First 3) -join ' | '
    $filesOk = $true
    foreach ($f in 'menu.py', 'rotoist_nuke.py', 'rotoist_simple.py', 'rotoist_selector.py', 'rotoist_plan.py', 'rotoist_monitor.py', 'rotoist_config.json', 'install_state.json') {
        if (-not (Test-Path -LiteralPath (Join-Path $loader $f))) { $filesOk = $false }
    }
    Check 'C1 loader files created in temp .nuke\Rotoist (incl. simple/selector/plan)' $filesOk
    $cfg = Get-Content -LiteralPath (Join-Path $loader 'rotoist_config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    Check 'C1 config: version 1.2.0, new program root, models, OFX, auto-detected CK' (
        $cfg.version -eq '1.2.0' -and (NormPath $cfg.program_root) -eq (NormPath $ProgramRoot) -and
        (NormPath $cfg.models_dir) -eq (NormPath (Join-Path $ProgramRoot 'models')) -and
        (NormPath $cfg.ofx_dir) -eq (NormPath (Join-Path $ProgramRoot 'dist\ofx')) -and
        (NormPath $cfg.corridorkey_backend) -eq (NormPath $ckReal) -and
        (Test-Path -LiteralPath $cfg.corridorkey_python)) ("root=$($cfg.program_root) ck=$($cfg.corridorkey_backend) py=$($cfg.corridorkey_python)")
    $initNow = Read-Utf8 $initPath
    $initLines = @($initNow -split "`r?`n" | Where-Object { $_ -ne '' })
    $origLines = @('import nuke', '# existing unrelated line - must be preserved', '# another line')
    $marker = "nuke.pluginAddPath(r'$(Fwd $loader)')  # Rotoist"
    $markerCount = @($initNow -split "`r?`n" | Where-Object { $_ -match 'Rotoist' -and $_ -match 'pluginAddPath' }).Count
    $prefixOk = $true
    for ($i = 0; $i -lt $origLines.Count; $i++) { if ($initLines[$i] -ne $origLines[$i]) { $prefixOk = $false } }
    Check 'C1 init.py: original lines preserved + exactly one marked Rotoist line' ($prefixOk -and $markerCount -eq 1 -and $initLines[-1] -eq $marker) ("markers=$markerCount last=$($initLines[-1])")
    $baks = @(Get-ChildItem -LiteralPath (Join-Path $loader 'backups') -Filter 'init.py.bak_*' -ErrorAction SilentlyContinue)
    Check 'C1 init.py backup created with original content' ($baks.Count -ge 1 -and ((Read-Utf8 $baks[0].FullName) -eq $origInit)) ("backups=$($baks.Count)")
    $env1 = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
    $envParts = @($env1 -split ';')
    Check 'C1 user OFX_PLUGIN_PATH gained new ofx_dir, kept existing entry' (
        @($envParts | Where-Object { (NormPath $_) -eq (NormPath $wantOfx) }).Count -eq 1 -and
        @($envParts | Where-Object { (NormPath $_) -eq (NormPath $baselineEnv) }).Count -eq 1 -and $envParts.Count -eq 2) $env1
    Check 'C1 unrelated file untouched' ((Get-FileHash -LiteralPath $customFile -Algorithm SHA256).Hash -eq $customHash)
    Check 'C1 -VerifyModels ran full manifest verification' ($r.out -match 'files=all' -and $r.out -match 'models: PASS') (($r.out -split "`n" | Where-Object { $_ -match 'Rotoist models verify:' } | Select-Object -First 1))

    # ---------------------------------------------------------------- 2. idempotent re-install
    Log '== C2. re-install is idempotent (no duplicate OFX entry / marker / backup) =='
    $envBefore = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
    $initBefore = Read-Utf8 $initPath
    $bakCountBefore = @(Get-ChildItem -LiteralPath (Join-Path $loader 'backups') -Filter 'init.py.bak_*').Count
    $r = Run-Cmd $install @('-NukeUserDir', $nukeDir, '-CKBackend', $ckReal)
    $envAfter = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
    $bakCountAfter = @(Get-ChildItem -LiteralPath (Join-Path $loader 'backups') -Filter 'init.py.bak_*').Count
    Check 'C2 re-install exits 0' ($r.code -eq 0) "exit=$($r.code)"
    Check 'C2 OFX env unchanged, init.py unchanged, no extra backup' (
        $envAfter -eq $envBefore -and (Read-Utf8 $initPath) -eq $initBefore -and $bakCountAfter -eq $bakCountBefore -and $r.out -match 'already present' -and $r.out -match 'already contains') (
        "envSame=$($envAfter -eq $envBefore) bak=$bakCountBefore/$bakCountAfter")

    # ---------------------------------------------------------------- 3. OFX entry migration from old program path
    Log '== C3. OFX_PLUGIN_PATH migration (old config ofx_dir replaced, unrelated entries preserved) =='
    $oldOfx = 'C:/Old_Rotoist/dist/ofx'
    $cfgOld = Get-Content -LiteralPath (Join-Path $loader 'rotoist_config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    $cfgOld.ofx_dir = $oldOfx
    Write-Utf8 (Join-Path $loader 'rotoist_config.json') ($cfgOld | ConvertTo-Json)
    Set-UserOfx ("$baselineEnv;$oldOfx;$(Fwd $wantOfx)")
    $r = Run-Cmd $install @('-NukeUserDir', $nukeDir)
    $envMig = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
    $migParts = @($envMig -split ';')
    Check 'C3 old ofx_dir entry removed, new one once, baseline kept' (
        $r.code -eq 0 -and $r.out -match 'migrated' -and
        @($migParts | Where-Object { (NormPath $_) -eq (NormPath $oldOfx) }).Count -eq 0 -and
        @($migParts | Where-Object { (NormPath $_) -eq (NormPath $wantOfx) }).Count -eq 1 -and
        @($migParts | Where-Object { (NormPath $_) -eq (NormPath $baselineEnv) }).Count -eq 1 -and $migParts.Count -eq 2) $envMig

    # ---------------------------------------------------------------- 4. uninstall
    Log '== C4. uninstall removes only Rotoist items (temp .nuke) =='
    $r = Run-Cmd $uninstall @('-NukeUserDir', $nukeDir)
    $envUn = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
    Check 'C4 uninstall exits 0, loader removed' ($r.code -eq 0 -and -not (Test-Path -LiteralPath $loader)) "exit=$($r.code)"
    Check 'C4 init.py restored byte-identical to original' ((Read-Utf8 $initPath) -eq $origInit) ("len=" + (Read-Utf8 $initPath).Length)
    Check 'C4 unrelated marker file still untouched' ((Test-Path -LiteralPath $customFile) -and (Get-FileHash -LiteralPath $customFile -Algorithm SHA256).Hash -eq $customHash)
    Check 'C4 user OFX_PLUGIN_PATH restored to baseline (Rotoist entry removed)' ((NormPath $envUn) -eq (NormPath $baselineEnv)) $envUn
    $r2 = Run-Cmd $uninstall @('-NukeUserDir', $nukeDir)
    Check 'C4 second uninstall safe (nothing to remove)' ($r2.code -eq 0 -and $r2.out -match 'nothing to remove') "exit=$($r2.code)"

    # ---------------------------------------------------------------- 5. CommonFiles mode against temp folders
    Log '== C5. -OfxMode CommonFiles copies bundle to target folder; uninstall removes it =='
    $nukeDir2 = Join-Path $clean 'user_nuke2'
    $commonDir = Join-Path $clean 'common_ofx'
    New-Item -ItemType Directory -Force -Path $nukeDir2, $commonDir | Out-Null
    Set-UserOfx $baselineEnv
    $r = Run-Cmd $install @('-NukeUserDir', $nukeDir2, '-OfxMode', 'CommonFiles', '-CommonOfx', $commonDir, '-CKBackend', $ckReal)
    $copied = Join-Path $commonDir 'Rotoist.ofx.bundle\Contents\Win64\Rotoist.ofx'
    $envCf = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
    Check 'C5 CommonFiles install copies bundle and leaves OFX env untouched' (
        $r.code -eq 0 -and (Test-Path -LiteralPath $copied) -and (Test-Path -LiteralPath (Join-Path $commonDir 'Rotoist.ofx.bundle\Contents\Resources\Licenses\THIRD_PARTY_NOTICES.md')) -and
        (NormPath $envCf) -eq (NormPath $baselineEnv)) "exit=$($r.code) env=$envCf"
    $r = Run-Cmd $uninstall @('-NukeUserDir', $nukeDir2, '-CommonOfx', $commonDir)
    Check 'C5 CommonFiles uninstall removes copied bundle' ($r.code -eq 0 -and -not (Test-Path -LiteralPath (Join-Path $commonDir 'Rotoist.ofx.bundle'))) "exit=$($r.code)"
} catch {
    Check 'clean install test exception' $false $_.Exception.Message
} finally {
    Set-UserOfx $origEnv
}

$fails = @($checks | Where-Object { -not $_.ok })
Log ("== M4 clean install/uninstall test: " + $(if ($fails.Count -eq 0) { 'PASS' } else { 'FAIL' }) + " ($($checks.Count - $fails.Count)/$($checks.Count)) ==")
$resLines = @($(if ($fails.Count -eq 0) { 'PASS' } else { 'FAIL' })) + @($checks | ForEach-Object { ($(if ($_.ok) { 'PASS ' } else { 'FAIL ' })) + $_.name + ' - ' + $_.detail })
Write-Utf8 $resPath (($resLines -join "`n") + "`n")
if ($fails.Count -gt 0) { exit 1 }
exit 0
