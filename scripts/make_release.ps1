# Rotoist release packager.
# Builds the GitHub Release assets for the one-command installer:
#   release\Rotoist-<Version>-ofx-bundle.zip      dist\ofx\Rotoist.ofx.bundle (Rotoist.ofx + DLLs + rotoist_cli.exe + Licenses)
#   release\Rotoist-<Version>-models-exported.zip models\{vitmatte,birefnet,classifier,Licenses} + manifest.json
#   release\Rotoist-Setup.cmd                     copy of install.cmd (standalone setup launcher)
#   release\checksums.txt                         sha256sum-style lines for the three files above
#
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File scripts\make_release.ps1 [-Version 1.3.0]
param(
    [string]$ProgramRoot = '',
    [string]$OutDir = '',
    [string]$Version = '1.3.0'
)
$ErrorActionPreference = 'Stop'
if (-not $ProgramRoot) { $ProgramRoot = Split-Path $PSScriptRoot -Parent }
$ProgramRoot = (Resolve-Path -LiteralPath $ProgramRoot).Path.TrimEnd('\')
if (-not $OutDir) { $OutDir = Join-Path $ProgramRoot 'release' }
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Force -Path $OutDir | Out-Null }
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path.TrimEnd('\')

function Fail([string]$m) { throw "[make_release] $m" }
function Info([string]$m) { Write-Host "[make_release] $m" }
function Sha256([string]$p) { (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLowerInvariant() }
function New-ZipFromStage([string]$stageDir, [string]$zipPath, [string[]]$entries) {
    if (Test-Path -LiteralPath $zipPath) { Remove-Item -LiteralPath $zipPath -Force }
    $tar = Get-Command tar.exe -ErrorAction SilentlyContinue
    if ($tar -and $tar.Source) {
        Push-Location -LiteralPath $stageDir
        try {
            & $tar.Source -a -c -f $zipPath @entries
            if ($LASTEXITCODE -ne 0) { Fail "tar.exe failed creating $zipPath (exit $LASTEXITCODE)" }
        } finally { Pop-Location }
    } else {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [System.IO.Compression.ZipFile]::CreateFromDirectory($stageDir, $zipPath, [System.IO.Compression.CompressionLevel]::Optimal, $false)
    }
}

# ---- 0. sanity checks ---------------------------------------------------------------------------
$bundleDir = Join-Path $ProgramRoot 'dist\ofx\Rotoist.ofx.bundle'
$bundleWin = Join-Path $bundleDir 'Contents\Win64'
$ofx = Join-Path $bundleWin 'Rotoist.ofx'
$cliBuild = Join-Path $ProgramRoot 'build\core\bin\Release\rotoist_cli.exe'
if (-not (Test-Path -LiteralPath $ofx)) { Fail "bundle not built: $ofx (run scripts\build.ps1 first)" }
if (-not (Test-Path -LiteralPath $cliBuild)) { Fail "CLI not built: $cliBuild (run scripts\build.ps1 first)" }
$licDir = Join-Path $bundleDir 'Contents\Resources\Licenses'
foreach ($lic in 'LICENSE.txt', 'NOTICE.txt', 'THIRD_PARTY_NOTICES.md', 'README.md', 'models\SAM-LICENSE.txt', 'models\vitmatte-weights-LICENSE.txt') {
    if (-not (Test-Path -LiteralPath (Join-Path $licDir $lic))) { Fail "bundle licence file missing: $(Join-Path $licDir $lic) (rebuild Rotoist with scripts\build.ps1)" }
}
$manifestPath = Join-Path $ProgramRoot 'models\manifest.json'
if (-not (Test-Path -LiteralPath $manifestPath)) { Fail "missing models\manifest.json" }
$manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($set in 'vitmatte', 'birefnet', 'classifier') {
    $meta = $manifest.sets.$set
    if (-not $meta) { Fail "manifest has no set '$set'" }
    foreach ($f in @($meta.files)) {
        $p = Join-Path (Join-Path $ProgramRoot ('models\' + $set)) ([string]$f.path -replace '/', '\')
        if (-not (Test-Path -LiteralPath $p)) { Fail "model file missing for release: $p" }
        if ((Get-Item -LiteralPath $p).Length -ne [int64]$f.size) { Fail "model file size mismatch for release: $p" }
    }
}
if (-not (Test-Path -LiteralPath (Join-Path $ProgramRoot 'install.cmd'))) { Fail "missing install.cmd" }

# ---- 1. stage OFX bundle (+ CLI in Win64) ------------------------------------------------------
$stageOfx = Join-Path $OutDir '_stage_ofx'
if (Test-Path -LiteralPath $stageOfx) { Remove-Item -LiteralPath $stageOfx -Recurse -Force }
$stageBundle = Join-Path $stageOfx 'dist\ofx'
New-Item -ItemType Directory -Force -Path $stageBundle | Out-Null
Info "staging OFX bundle ..."
Copy-Item -LiteralPath $bundleDir -Destination (Join-Path $stageBundle 'Rotoist.ofx.bundle') -Recurse -Force
Copy-Item -LiteralPath $cliBuild -Destination (Join-Path $stageBundle 'Rotoist.ofx.bundle\Contents\Win64\rotoist_cli.exe') -Force
# also keep the in-repo bundle CLI in sync (used by loader config / tests)
if (-not (Test-Path -LiteralPath (Join-Path $bundleWin 'rotoist_cli.exe'))) {
    Copy-Item -LiteralPath $cliBuild -Destination (Join-Path $bundleWin 'rotoist_cli.exe') -Force
}
$ofxName = "Rotoist-$Version-ofx-bundle.zip"
$ofxZip = Join-Path $OutDir $ofxName
Info "creating $ofxName ..."
New-ZipFromStage $stageOfx $ofxZip @('dist')
if (-not (Test-Path -LiteralPath $ofxZip) -or (Get-Item -LiteralPath $ofxZip).Length -lt 100MB) { Fail "OFX bundle zip looks wrong: $ofxZip" }

# ---- 2. stage exported models (+ licences + manifest) ------------------------------------------
$stageModels = Join-Path $OutDir '_stage_models'
if (Test-Path -LiteralPath $stageModels) { Remove-Item -LiteralPath $stageModels -Recurse -Force }
$stageModelsRoot = Join-Path $stageModels 'models'
New-Item -ItemType Directory -Force -Path $stageModelsRoot | Out-Null
Info "staging exported models ..."
foreach ($set in 'vitmatte', 'birefnet', 'classifier') {
    $meta = $manifest.sets.$set
    foreach ($f in @($meta.files)) {
        $rel = [string]$f.path -replace '/', '\'
        $src = Join-Path (Join-Path $ProgramRoot ('models\' + $set)) $rel
        $dst = Join-Path (Join-Path $stageModelsRoot $set) $rel
        $dstDir = Split-Path -Path $dst -Parent
        if (-not (Test-Path -LiteralPath $dstDir)) { New-Item -ItemType Directory -Force -Path $dstDir | Out-Null }
        Copy-Item -LiteralPath $src -Destination $dst -Force
    }
}
Copy-Item -LiteralPath $manifestPath -Destination (Join-Path $stageModelsRoot 'manifest.json') -Force
$modelLic = Join-Path $stageModelsRoot 'Licenses'
$modelLicModels = Join-Path $modelLic 'models'
New-Item -ItemType Directory -Force -Path $modelLicModels | Out-Null
Copy-Item -Path (Join-Path $ProgramRoot 'licenses\models\*') -Destination $modelLicModels -Recurse -Force
Copy-Item -LiteralPath (Join-Path $ProgramRoot 'licenses\classifier-torchvision-LICENSE.txt') -Destination $modelLic -Force
Copy-Item -LiteralPath (Join-Path $ProgramRoot 'LICENSE') -Destination (Join-Path $modelLic 'Rotoist-LICENSE.txt') -Force
Copy-Item -LiteralPath (Join-Path $ProgramRoot 'NOTICE') -Destination (Join-Path $modelLic 'NOTICE.txt') -Force
Copy-Item -LiteralPath (Join-Path $ProgramRoot 'THIRD_PARTY_NOTICES.md') -Destination (Join-Path $modelLic 'THIRD_PARTY_NOTICES.md') -Force
Copy-Item -LiteralPath (Join-Path $ProgramRoot 'licenses\models\README.txt') -Destination (Join-Path $modelLic 'README.txt') -Force
$modelsName = "Rotoist-$Version-models-exported.zip"
$modelsZip = Join-Path $OutDir $modelsName
Info "creating $modelsName ..."
New-ZipFromStage $stageModels $modelsZip @('models')
if (-not (Test-Path -LiteralPath $modelsZip) -or (Get-Item -LiteralPath $modelsZip).Length -lt 100MB) { Fail "models zip looks wrong: $modelsZip" }

# ---- 3. setup cmd + checksums -------------------------------------------------------------------
$setupName = 'Rotoist-Setup.cmd'
$setupOut = Join-Path $OutDir $setupName
Copy-Item -LiteralPath (Join-Path $ProgramRoot 'install.cmd') -Destination $setupOut -Force

$lines = @()
foreach ($f in @($ofxZip, $modelsZip, $setupOut)) {
    $n = Split-Path -Path $f -Leaf
    $lines += ("{0}  {1}" -f (Sha256 $f), $n)
}
$checksumPath = Join-Path $OutDir 'checksums.txt'
[IO.File]::WriteAllText($checksumPath, (($lines -join "`n") + "`n"), (New-Object System.Text.UTF8Encoding($false)))

# ---- 4. cleanup staging + report ---------------------------------------------------------------
Remove-Item -LiteralPath $stageOfx, $stageModels -Recurse -Force -ErrorAction SilentlyContinue
Info "release assets in $OutDir :"
foreach ($f in @($ofxZip, $modelsZip, $setupOut, $checksumPath)) {
    $fi = Get-Item -LiteralPath $f
    $mb = [math]::Round($fi.Length / 1MB, 1)
    if ($fi.Length -ge 2GB) { Fail "asset exceeds GitHub's 2 GB limit: $($fi.Name) ($mb MB)" }
    Info ("  {0,-42} {1,8} MB  sha256={2}" -f $fi.Name, $mb, (Sha256 $f).Substring(0, 16))
    if ($fi.Name -like '*.zip') {
        $tar = Get-Command tar.exe -ErrorAction SilentlyContinue
        if ($tar -and $tar.Source) {
            $entries = @(& $tar.Source -tf $f)
            if ($LASTEXITCODE -ne 0 -or $entries.Count -lt 5) { Fail "zip integrity check failed: $f" }
            Info ("    entries: {0} (first: {1})" -f $entries.Count, $entries[0])
        }
    }
}
Info "done"
