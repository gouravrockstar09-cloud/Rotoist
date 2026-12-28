# verify_isolation.ps1 — compares the protected paths against docs\baseline\snapshot.json.
# Exit code 0 = no unexpected change; 1 = protected content changed / disappeared.
#
# -AllowPlanned permits only the Rotoist-owned additions:
#   * extra files under ~/.nuke\Rotoist\  (the loader folder)
#   * extra lines in ~/.nuke\init.py that contain "Rotoist" (the marked pluginAddPath block)
#   * extra entry "Rotoist.ofx.bundle" in the Common OFX plugins folder
# and Nuke's own volatile runtime state (Nuke rewrites these itself whenever the artist uses Nuke):
#   * top-level ~/.nuke UI state: tab_stats.dat, recent_files, uistate.ini, ScriptEditorHistory.xml,
#     FileChooser_Favorites.pref (modified only; missing files still fail)
#   * Python bytecode caches: __pycache__\*.pyc|*.pyo created when Nuke/Python imports user plugins
# Everything else — modified/missing files, plugin code, scripts, preferences, extra files elsewhere — is a failure.
# Strict mode (without -AllowPlanned) still requires the exact M0 baseline.
[CmdletBinding()]
param(
    [string]$Snapshot = '',
    [string]$NukeUserDir = '',
    [string]$CKBackend = '',
    [string]$CommonOfx = 'C:\Program Files\Common Files\OFX\Plugins',
    [switch]$AllowPlanned
)
$ErrorActionPreference = 'Stop'
if (-not $Snapshot) { $Snapshot = Join-Path (Split-Path $PSScriptRoot -Parent) 'docs\baseline\snapshot.json' }
if (-not $NukeUserDir) { $NukeUserDir = Join-Path $env:USERPROFILE '.nuke' }
if (-not $CKBackend) {
    $repoRoot = Split-Path $PSScriptRoot -Parent
    $ckCands = @(
        (Join-Path $repoRoot 'third_party\CorridorKey2.0'),
        (Join-Path (Split-Path $repoRoot -Parent) 'CorridorKey\CorridorKey2.0'),
        (Join-Path $env:USERPROFILE 'CorridorKey\CorridorKey2.0'),
        'C:\CorridorKey\CorridorKey2.0'
    )
    foreach ($c in $ckCands) { if ($c -and (Test-Path -LiteralPath (Join-Path $c 'corridorkey\runtime.py'))) { $CKBackend = $c; break } }
    if (-not $CKBackend) { $CKBackend = $ckCands[0] }
}
if (-not (Test-Path -LiteralPath $Snapshot)) { Write-Error "snapshot not found: $Snapshot"; exit 2 }
$snap = Get-Content -LiteralPath $Snapshot -Raw -Encoding UTF8 | ConvertFrom-Json

$fail = 0
function Normalize([string]$p) { $p -replace '/', '\' }
function Sha([string]$p) { (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLowerInvariant() }

function Compare-Files {
    param([string]$Label, [string]$Root, $Records, [scriptblock]$PathFilter, [scriptblock]$ExtraAllowed, [scriptblock]$ModifiedAllowed)
    $base = (Resolve-Path -LiteralPath $Root).Path.TrimEnd('\')
    $expected = @{}
    foreach ($r in $Records) { $expected[(Normalize $r.path)] = $r }
    $current = @{}
    $all = Get-ChildItem -LiteralPath $base -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object {
        $rel = $_.FullName.Substring($base.Length).TrimStart('\')
        & $PathFilter $rel
    }
    foreach ($f in $all) {
        $rel = Normalize ($f.FullName.Substring($base.Length).TrimStart('\'))
        $current[$rel] = $f
    }
    $modified = 0; $missing = 0; $extra = 0
    foreach ($k in $expected.Keys) {
        if (-not $current.ContainsKey($k)) { Write-Host ("  MISSING  [{0}] {1}" -f $Label, $k); $missing++; continue }
        $f = $current[$k]
        $h = Sha $f.FullName
        if ($h -ne $expected[$k].sha256) {
            if ($ModifiedAllowed -and (& $ModifiedAllowed $k $f.FullName)) { Write-Host ("  allowed change [{0}] {1}" -f $Label, $k) }
            else { Write-Host ("  MODIFIED [{0}] {1}" -f $Label, $k); $modified++ }
        }
    }
    foreach ($k in $current.Keys) {
        if (-not $expected.ContainsKey($k)) {
            if ($ExtraAllowed -and (& $ExtraAllowed $k)) { }
            else { Write-Host ("  EXTRA    [{0}] {1}" -f $Label, $k); $extra++ }
        }
    }
    Write-Host ("[{0}] expected={1} present={2} modified={3} missing={4} unexpected-extra={5}" -f $Label, $expected.Count, $current.Count, $modified, $missing, $extra)
    return ($modified + $missing + $extra)
}

Write-Host ("Isolation check against {0} (AllowPlanned={1})" -f $Snapshot, [bool]$AllowPlanned)

# ---- ~/.nuke ----------------------------------------------------------------------------------
$nukeFilter = { param($rel) $true }
$nukeRuntimeUiState = @('tab_stats.dat', 'recent_files', 'uistate.ini', 'ScriptEditorHistory.xml', 'FileChooser_Favorites.pref')
$nukeExtra = { param($rel) $AllowPlanned -and (($rel -match '^Rotoist(\\|$)') -or ($rel -match '(^|\\)__pycache__\\.*\.(pyc|pyo)$')) }

function Test-InitPyPlannedChange {
    # allowed only if every baseline line is still present, in order, and every added line is a
    # Rotoist-marked pluginAddPath line.
    # snapshot records are {value, ...} objects (from the M0 PowerShell capture); accept plain strings too
    $orig = @($snap.nukeUserDir.initPyLines | ForEach-Object { if ($_ -is [string]) { $_ } else { [string]$_.value } })
    $cur = @(Get-Content -LiteralPath (Join-Path $NukeUserDir 'init.py') -Encoding UTF8)
    $i = 0
    foreach ($line in $cur) {
        if ($i -lt $orig.Count -and $line -eq $orig[$i]) { $i++; continue }
        if ($line -notmatch 'Rotoist') { Write-Host ("  init.py unexpected line: {0}" -f $line); return $false }
        if ($line -notmatch 'pluginAddPath') { Write-Host ("  init.py Rotoist line is not a pluginAddPath: {0}" -f $line); return $false }
    }
    if ($i -ne $orig.Count) { Write-Host ("  init.py baseline lines altered (matched {0}/{1})" -f $i, $orig.Count); return $false }
    return $true
}

$nukeModAllowed = {
    param($rel, $full)
    if (-not $AllowPlanned) { return $false }
    if ($rel -eq 'init.py') { return (Test-InitPyPlannedChange) }
    if ($nukeRuntimeUiState -contains $rel) { return $true }
    return $false
}
$fail += Compare-Files -Label 'nuke' -Root $NukeUserDir -Records $snap.nukeUserDir.files -PathFilter $nukeFilter -ExtraAllowed $nukeExtra -ModifiedAllowed $nukeModAllowed

if (Test-Path -LiteralPath (Join-Path $NukeUserDir 'init.py')) {
    $initLines = @(Get-Content -LiteralPath (Join-Path $NukeUserDir 'init.py') -Encoding UTF8)
    Write-Host ("[init.py] lines={0}; Rotoist-marked lines={1}" -f $initLines.Count, @($initLines | Where-Object { $_ -match 'Rotoist' }).Count)
}

# ---- CorridorKey backend ----------------------------------------------------------------------
$ckFilter = { param($rel) -not ($rel -match '(^|\\)(_conda|__pycache__|\.git)(\\|$)') }
if (Test-Path -LiteralPath (Join-Path $CKBackend 'corridorkey\runtime.py')) {
    $fail += Compare-Files -Label 'corridorkey' -Root $CKBackend -Records $snap.corridorKey.files -PathFilter $ckFilter
} else {
    Write-Host ("[corridorkey] skipped (backend not found: {0})" -f $CKBackend)
}

# ---- Common OFX plugins: names only -----------------------------------------------------------
$curOfx = @()
if (Test-Path -LiteralPath $CommonOfx) {
    $curOfx = Get-ChildItem -LiteralPath $CommonOfx -Force -ErrorAction SilentlyContinue | ForEach-Object { $_.Name }
}
$expOfx = @($snap.commonOfx.entries | ForEach-Object { $_.name })
$ofxFail = 0
foreach ($n in $expOfx) { if ($curOfx -notcontains $n) { Write-Host ("  MISSING  [common-ofx] {0}" -f $n); $ofxFail++ } }
foreach ($n in $curOfx) {
    if ($expOfx -notcontains $n) {
        if ($AllowPlanned -and $n -eq 'Rotoist.ofx.bundle') { }
        else { Write-Host ("  EXTRA    [common-ofx] {0}" -f $n); $ofxFail++ }
    }
}
Write-Host ("[common-ofx] expected={0} present={1} problems={2}" -f $expOfx.Count, @($curOfx).Count, $ofxFail)
$fail += $ofxFail

if ($fail -eq 0) { Write-Host "RESULT: PASS - no protected content changed."; exit 0 }
else { Write-Host ("RESULT: FAIL - {0} isolation problem(s)." -f $fail); exit 1 }
