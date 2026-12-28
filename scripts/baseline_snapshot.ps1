# baseline_snapshot.ps1 — records hashes of everything Rotoist must never modify.
# Output: docs\baseline\snapshot.json
[CmdletBinding()]
param(
    [string]$OutFile = '',
    [string]$NukeUserDir = '',
    [string]$CKBackend = '',
    [string]$CommonOfx = 'C:\Program Files\Common Files\OFX\Plugins'
)
$ErrorActionPreference = 'Stop'
if (-not $OutFile) { $OutFile = Join-Path (Split-Path $PSScriptRoot -Parent) 'docs\baseline\snapshot.json' }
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
$sw = [System.Diagnostics.Stopwatch]::StartNew()

function Get-FileRecord {
    param([string]$Base, [System.IO.FileInfo]$File)
    try {
        $h = (Get-FileHash -LiteralPath $File.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    } catch {
        return $null   # unreadable / dangling link -> skipped and counted
    }
    $rel = $File.FullName.Substring($Base.Length).TrimStart('\')
    [ordered]@{
        path   = $rel
        size   = [int64]$File.Length
        mtime  = $File.LastWriteTimeUtc.ToString('o')
        sha256 = $h
    }
}

# ---- 1) ~/.nuke (recursive, all files) --------------------------------------------------------
$nukeFiles = @()
$nukeSkipped = @()
if (Test-Path -LiteralPath $NukeUserDir) {
    $base = (Resolve-Path -LiteralPath $NukeUserDir).Path.TrimEnd('\')
    $all = Get-ChildItem -LiteralPath $base -Recurse -File -Force -ErrorAction SilentlyContinue
    foreach ($f in $all) {
        $rec = Get-FileRecord -Base $base -File $f
        if ($rec) { $nukeFiles += $rec } else { $nukeSkipped += $f.FullName.Substring($base.Length).TrimStart('\') }
    }
}
Write-Host ("[baseline] .nuke files hashed: {0} (skipped unreadable: {1})" -f $nukeFiles.Count, $nukeSkipped.Count)

# ---- 2) CorridorKey 2.0 backend (skip _conda, __pycache__, .git) -------------------------------
$ckFiles = @()
$ckSkipped = @()
if (Test-Path -LiteralPath $CKBackend) {
    $base = (Resolve-Path -LiteralPath $CKBackend).Path.TrimEnd('\')
    $all = Get-ChildItem -LiteralPath $base -Recurse -File -Force -ErrorAction SilentlyContinue | Where-Object {
        $rel = $_.FullName.Substring($base.Length).TrimStart('\')
        -not ($rel -match '(^|\\)(_conda|__pycache__|\.git)(\\|$)')
    }
    foreach ($f in $all) {
        $rec = Get-FileRecord -Base $base -File $f
        if ($rec) { $ckFiles += $rec } else { $ckSkipped += $f.FullName.Substring($base.Length).TrimStart('\') }
    }
}
$ckPython = Join-Path $CKBackend '_conda\envs\corridorkey\python.exe'
if (-not (Test-Path -LiteralPath $ckPython)) { $ckPython = Join-Path $CKBackend '_conda\envs\corridorkey\Scripts\python.exe' }
Write-Host ("[baseline] CorridorKey backend files hashed: {0}" -f $ckFiles.Count)

# ---- 3) Common OFX plugins: names only (existing bundles must not disappear) ------------------
$ofxEntries = @()
if (Test-Path -LiteralPath $CommonOfx) {
    $ofxEntries = Get-ChildItem -LiteralPath $CommonOfx -Force -ErrorAction SilentlyContinue | ForEach-Object {
        [ordered]@{ name = $_.Name; type = $(if ($_.PSIsContainer) { 'dir' } else { 'file' }) }
    }
}

$initPyPath = Join-Path $NukeUserDir 'init.py'
$initPyLines = @()
if (Test-Path -LiteralPath $initPyPath) { $initPyLines = @(Get-Content -LiteralPath $initPyPath -Encoding UTF8) }

$snapshot = [ordered]@{
    schemaVersion = 1
    createdUtc    = [DateTime]::UtcNow.ToString('o')
    machine       = $env:COMPUTERNAME
    user          = $env:USERNAME
    nukeUserDir   = [ordered]@{ root = $NukeUserDir; initPyLines = $initPyLines; fileCount = $nukeFiles.Count; skipped = $nukeSkipped; files = $nukeFiles }
    corridorKey   = [ordered]@{
        root           = $CKBackend
        skippedDirs    = @('_conda', '__pycache__', '.git')
        condaPython    = $ckPython
        condaPythonOk  = (Test-Path -LiteralPath $ckPython)
        fileCount      = $ckFiles.Count
        skipped        = $ckSkipped
        files          = $ckFiles
    }
    commonOfx     = [ordered]@{ root = $CommonOfx; entries = $ofxEntries }
}

$outDir = Split-Path $OutFile -Parent
if (-not (Test-Path -LiteralPath $outDir)) { New-Item -ItemType Directory -Force -Path $outDir | Out-Null }
$snapshot | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $OutFile -Encoding UTF8
$sw.Stop()
Write-Host ("[baseline] wrote {0} ({1:N1} KB) in {2:N1}s" -f $OutFile, ((Get-Item -LiteralPath $OutFile).Length / 1KB), $sw.Elapsed.TotalSeconds)
