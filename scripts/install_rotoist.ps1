<#
.SYNOPSIS
  Rotoist installer for Foundry Nuke 17.1 on Windows (CorridorKey-style loader folder).

.DESCRIPTION
  Creates / changes ONLY Rotoist-owned items:
    * %USERPROFILE%\.nuke\Rotoist\        loader folder: menu.py, rotoist_nuke.py, rotoist_config.json,
                                          install_state.json, backups\init.py.bak_<timestamp>
    * %USERPROFILE%\.nuke\init.py         ONE appended marked line (after backing up the original):
                                          nuke.pluginAddPath(r'C:/Users/<you>/.nuke/Rotoist')  # Rotoist
    * per-user OFX_PLUGIN_PATH entry      pointing at <program>\dist\ofx            (OfxMode UserEnv, default)
      or  C:\Program Files\Common Files\OFX\Plugins\Rotoist.ofx.bundle (OfxMode CommonFiles, needs write access)

  Existing init.py content, ~/.nuke\CorridorKey, Cattery, NukeSurvivalToolkit, comfyui2nuke, existing OFX
  bundles and the CorridorKey 2.0 backend are never modified.  Undo with uninstall_rotoist.ps1.
  Re-running the installer updates the loader/config/model paths; if the program folder moved, the old
  Rotoist OFX_PLUGIN_PATH entry recorded in the previous config is replaced by the new one.

  CorridorKey 2.0 is auto-detected (read-only): existing config, ROTOIST_CK_BACKEND, <ProgramRoot>\third_party\
  CorridorKey2.0 (installed by install.cmd), sibling folders and a shallow scan; set -CKBackend to override.
  Rotoist works without it (ViTMatte / SAM mask modes); CorridorKey modes need it.

  At the end a doctor summary checks the bundle, loader, init.py marker, OFX path, OCIO config, required
  model files (fast existence+size check), CorridorKey backend and worker script.

.PARAMETER ProgramRoot
  Rotoist program folder (default: parent of the scripts folder).

.PARAMETER OfxMode
  UserEnv     = add <ProgramRoot>\dist\ofx to the user OFX_PLUGIN_PATH environment variable (default).
  CommonFiles = copy the bundle into the Common Files OFX plugin folder instead.

.PARAMETER CKBackend
  CorridorKey 2.0 backend folder. Empty = auto-detect. Used read-only (never written).

.PARAMETER DownloadModels
  Fetch missing or corrupt hosted runtime model files (SAM 3.1) from Hugging Face with SHA-256
  verification (tools\fetch_models.py --download --set sam31). Requires a Python interpreter (tools\refenv
  is preferred). Add -WithSam3Text to also fetch the optional legacy SAM 3 text-prompt set (1.8 GB).

.PARAMETER VerifyModels
  Run a full SHA-256 verification of every runtime model file in models\manifest.json after install
  (tools\fetch_models.py --verify --files all; includes the optional sam3 set when installed).

.PARAMETER WithSam3Text
  Also fetch/verify the optional legacy SAM 3 text-prompt set (models\sam3, 1.8 GB). Not used by the
  simple workflow.

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_rotoist.ps1
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\install_rotoist.ps1 -DownloadModels
#>
[CmdletBinding()]
param(
    [string]$ProgramRoot = '',
    [ValidateSet('UserEnv', 'CommonFiles')]
    [string]$OfxMode = 'UserEnv',
    [string]$NukeUserDir = '',
    [string]$CKBackend = '',
    [string]$CommonOfx = 'C:\Program Files\Common Files\OFX\Plugins',
    [switch]$DownloadModels,
    [switch]$VerifyModels,
    [switch]$WithSam3Text
)
$ErrorActionPreference = 'Stop'

$Version = '1.3.0'
function Fwd([string]$p) { return ($p -replace '\\', '/') }
function NormPath([string]$p) { return (($p -replace '/', '\').TrimEnd('\')).ToLowerInvariant() }
function Write-Utf8NoBom([string]$path, [string]$text) {
    [IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
}
function Send-EnvChange {
    try {
        if (-not ('Rotoist.Native' -as [type])) {
            Add-Type -Namespace Rotoist -Name Native -MemberDefinition @'
[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam, uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);
'@
        }
        $res = [UIntPtr]::Zero
        [void][Rotoist.Native]::SendMessageTimeout([IntPtr]0xffff, 0x001A, [UIntPtr]::Zero, "Environment", 2, 5000, [ref]$res)
    } catch { }
}

if (-not $ProgramRoot) { $ProgramRoot = Split-Path $PSScriptRoot -Parent }
$ProgramRoot = (Resolve-Path -LiteralPath $ProgramRoot).Path.TrimEnd('\')
$bundleDir = Join-Path $ProgramRoot 'dist\ofx\Rotoist.ofx.bundle'
$ofxBinary = Join-Path $bundleDir 'Contents\Win64\Rotoist.ofx'
if (-not (Test-Path -LiteralPath $ofxBinary)) {
    throw "Rotoist.ofx bundle not found: $ofxBinary  (build the 'Rotoist' target first: cmake --build build\core --config Release --target Rotoist)"
}
$nukeSrc = Join-Path $ProgramRoot 'nuke'
$loaderSources = @(Get-ChildItem -LiteralPath $nukeSrc -File -Filter '*.py' -ErrorAction SilentlyContinue | ForEach-Object { $_.Name })
foreach ($f in 'menu.py', 'rotoist_nuke.py', 'rotoist_simple.py', 'rotoist_selector.py', 'rotoist_plan.py', 'rotoist_monitor.py') {
    if (-not (Test-Path -LiteralPath (Join-Path $nukeSrc $f))) { throw "missing loader source: $nukeSrc\$f" }
}
if (-not $NukeUserDir) { $NukeUserDir = Join-Path $env:USERPROFILE '.nuke' }
if (-not (Test-Path -LiteralPath $NukeUserDir)) { New-Item -ItemType Directory -Force -Path $NukeUserDir | Out-Null }
$loader = Join-Path $NukeUserDir 'Rotoist'
$backups = Join-Path $loader 'backups'

# ---- previous config (for OFX path + CK backend migration) -------------------------------------
$oldConfig = $null
$oldConfigPath = Join-Path $loader 'rotoist_config.json'
if (Test-Path -LiteralPath $oldConfigPath) {
    try { $oldConfig = Get-Content -LiteralPath $oldConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $oldConfig = $null }
}

# ---- model / backend auto-detection ---------------------------------------------------------
$modelsDir = Join-Path $ProgramRoot 'models'
$cacheRoot = Join-Path $ProgramRoot 'cache\Rotoist'

function Test-CkBackend([string]$p) {
    if (-not $p) { return $false }
    return (Test-Path -LiteralPath (Join-Path $p 'corridorkey\runtime.py'))
}
function Find-CkPython([string]$backend) {
    $cands = @(
        (Join-Path $backend '_conda\envs\corridorkey\python.exe'),
        (Join-Path $backend '_conda\envs\corridorkey\Scripts\python.exe'),
        (Join-Path $backend '_conda\python.exe'),
        (Join-Path $backend '_conda\Scripts\python.exe'),
        (Join-Path $backend 'venv\Scripts\python.exe'),
        (Join-Path $backend '.venv\Scripts\python.exe')
    )
    foreach ($c in $cands) { if ($c -and (Test-Path -LiteralPath $c)) { return $c } }
    $envs = Join-Path $backend '_conda\envs'
    if (Test-Path -LiteralPath $envs) {
        $hit = Get-ChildItem -LiteralPath $envs -Directory -ErrorAction SilentlyContinue |
            ForEach-Object { @((Join-Path $_.FullName 'python.exe'), (Join-Path $_.FullName 'Scripts\python.exe')) } |
            Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
        if ($hit) { return $hit }
    }
    return ''
}

$ckCandidate = ''
$ckAuto = $true
if ($CKBackend) {
    $ckAuto = $false
    if (-not (Test-Path -LiteralPath $CKBackend)) { throw "-CKBackend folder not found: $CKBackend" }
    $ckCandidate = (Resolve-Path -LiteralPath $CKBackend).Path
    if (-not (Test-CkBackend $ckCandidate)) { throw "-CKBackend is not a CorridorKey 2.0 backend (corridorkey\runtime.py not found): $ckCandidate" }
} else {
    $tries = @()
    if ($env:ROTOIST_CK_BACKEND) { $tries += $env:ROTOIST_CK_BACKEND }
    if ($oldConfig -and $oldConfig.corridorkey_backend) { $tries += [string]$oldConfig.corridorkey_backend }
    $tries += (Join-Path $ProgramRoot 'third_party\CorridorKey2.0')
    $tries += (Join-Path (Split-Path $ProgramRoot -Parent) 'CorridorKey\CorridorKey2.0')
    if ($env:USERPROFILE) { $tries += (Join-Path $env:USERPROFILE 'CorridorKey\CorridorKey2.0') }
    $tries += 'C:\CorridorKey\CorridorKey2.0'
    foreach ($t in $tries) {
        if ($t -and (Test-CkBackend $t)) { $ckCandidate = (Resolve-Path -LiteralPath $t).Path; break }
    }
    if (-not $ckCandidate) {
        # shallow scan of the parent folder for */CorridorKey2.0 (avoids known install locations above)
        $parent = Split-Path $ProgramRoot -Parent
        $found = Get-ChildItem -LiteralPath $parent -Filter 'CorridorKey2.0' -Directory -Recurse -Depth 2 -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($found -and (Test-CkBackend $found.FullName)) { $ckCandidate = $found.FullName }
    }
}
$ckFound = [bool]($ckCandidate -and (Test-CkBackend $ckCandidate))
if (-not $ckFound) {
    if (-not $ckAuto) { throw "-CKBackend is not a CorridorKey 2.0 backend: $ckCandidate" }
    $ckCandidate = ''
    if ($oldConfig -and $oldConfig.corridorkey_backend) { $ckCandidate = [string]$oldConfig.corridorkey_backend }
}
$ckCandidate = if ($ckCandidate) { Fwd $ckCandidate } else { '' }
$ckPython = if ($ckFound) { Find-CkPython $ckCandidate } else { '' }
if (-not $ckPython -and $ckCandidate) {
    foreach ($rel in @('_conda\envs\corridorkey\python.exe', '_conda\envs\corridorkey\Scripts\python.exe', '_conda\python.exe')) {
        $t = Join-Path ($ckCandidate -replace '/', '\') $rel
        if (Test-Path -LiteralPath $t) { $ckPython = $t; break }
    }
}
$ckPythonN = if ($ckPython) { Fwd $ckPython } else { '' }
$ckRuntimeOk = $ckFound -and $ckPythonN -and (Test-Path -LiteralPath $ckPythonN)

# ---- 1. loader folder -----------------------------------------------------------------------
New-Item -ItemType Directory -Force -Path $loader | Out-Null
foreach ($lf in $loaderSources) {
    Copy-Item -LiteralPath (Join-Path $nukeSrc $lf) -Destination (Join-Path $loader $lf) -Force
}

$config = [ordered]@{
    version             = $Version
    program_root        = (Fwd $ProgramRoot)
    models_dir          = (Fwd $modelsDir)
    cache_root          = (Fwd $cacheRoot)
    ofx_dir             = (Fwd (Join-Path $ProgramRoot 'dist\ofx'))
    ofx_bundle          = (Fwd $bundleDir)
    corridorkey_backend = $ckCandidate
    corridorkey_python  = $ckPythonN
    cli                 = ''
    python_tools        = (Fwd (Join-Path $ProgramRoot 'tools\refenv\Scripts\python.exe'))
}
$cliCands = @(
    (Join-Path $ProgramRoot 'build\core\bin\Release\rotoist_cli.exe'),
    (Join-Path $ProgramRoot 'dist\ofx\Rotoist.ofx.bundle\Contents\Win64\rotoist_cli.exe'),
    (Join-Path $ProgramRoot 'bin\rotoist_cli.exe')
)
foreach ($c in $cliCands) { if (Test-Path -LiteralPath $c) { $config.cli = Fwd $c; break } }
if (-not $config.cli) { $config.cli = Fwd $cliCands[0] }
Write-Utf8NoBom (Join-Path $loader 'rotoist_config.json') ($config | ConvertTo-Json)

# ---- 2. init.py marked line (with backup) ---------------------------------------------------
$initPy = Join-Path $NukeUserDir 'init.py'
$markerLine = "nuke.pluginAddPath(r'$(Fwd $loader)')  # Rotoist"
$initState = 'not present'
$backupInit = {
    param([string]$text)
    New-Item -ItemType Directory -Force -Path $backups | Out-Null
    $stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
    Copy-Item -LiteralPath $initPy -Destination (Join-Path $backups ("init.py.bak_" + $stamp)) -Force
}
if (-not (Test-Path -LiteralPath $initPy)) {
    Write-Utf8NoBom $initPy ($markerLine + "`r`n")
    $initState = 'created'
} else {
    $raw = [IO.File]::ReadAllText($initPy, [Text.Encoding]::UTF8)
    $nl = if ($raw.Contains("`r`n")) { "`r`n" } else { "`n" }
    $body = $raw.TrimEnd("`r", "`n")
    $allLines = @()
    if ($body.Length -gt 0) { $allLines = @($body -split "`r?`n") }
    # our marked lines (must contain both Rotoist and pluginAddPath); every other line is preserved verbatim
    $kept = @($allLines | Where-Object { -not (($_ -match 'Rotoist') -and ($_ -match 'pluginAddPath')) })
    $hadOurs = ($kept.Count -ne $allLines.Count)
    if ($raw.Length -eq 0) {
        Write-Utf8NoBom $initPy ($markerLine + $nl)
        $initState = 'created'
    } elseif ($hadOurs -and (($kept + $markerLine) -join $nl) -eq $body) {
        $initState = 'already present'
    } else {
        & $backupInit $raw
        $newLines = @($kept + $markerLine)
        Write-Utf8NoBom $initPy (($newLines -join $nl) + $nl)
        if ($hadOurs) { $initState = 'Rotoist line normalised (single line, backup in Rotoist\backups)' }
        else { $initState = 'appended (backup in Rotoist\backups)' }
    }
}

# ---- 3. OFX load path -----------------------------------------------------------------------
$ofxDir = Join-Path $ProgramRoot 'dist\ofx'
$wantOfx = Fwd $ofxDir
$envEntry = $null
$commonBundle = $null
if ($OfxMode -eq 'UserEnv') {
    $cur = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
    $parts = @()
    if ($cur) { $parts = @($cur -split ';' | Where-Object { $_ -and $_.Trim() }) }
    $newParts = @()
    foreach ($p in $parts) { if ((NormPath $p) -ne (NormPath $wantOfx)) { $newParts += $p } }
    $have = ($newParts.Count -ne $parts.Count)
    $removedOld = @()
    if ($oldConfig -and $oldConfig.ofx_dir) {
        $oldOfx = [string]$oldConfig.ofx_dir
        if ($oldOfx -and ((NormPath $oldOfx) -ne (NormPath $wantOfx))) {
            $keep = @()
            foreach ($p in $newParts) {
                if ((NormPath $p) -eq (NormPath $oldOfx)) { $removedOld += $p } else { $keep += $p }
            }
            $newParts = $keep
        }
    }
    $changed = ($removedOld.Count -gt 0) -or (-not $have)
    $finalParts = @($newParts + $wantOfx)
    if ($changed) {
        [Environment]::SetEnvironmentVariable('OFX_PLUGIN_PATH', ($finalParts -join ';'), 'User')
        Send-EnvChange
    }
    if ($removedOld.Count -gt 0) { $envState = "user OFX_PLUGIN_PATH migrated $($removedOld -join ', ') -> $wantOfx" }
    elseif ($have) { $envState = "user OFX_PLUGIN_PATH already contains $wantOfx" }
    else { $envState = "user OFX_PLUGIN_PATH += $wantOfx" }
    $envEntry = $wantOfx
} else {
    $dest = Join-Path $CommonOfx 'Rotoist.ofx.bundle'
    try {
        if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Recurse -Force }
        Copy-Item -LiteralPath $bundleDir -Destination $dest -Recurse -Force
    } catch {
        throw "cannot copy the bundle to ${dest}: $($_.Exception.Message)  (run elevated, or use -OfxMode UserEnv)"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $dest 'Contents\Win64\Rotoist.ofx'))) { throw "bundle copy failed: $dest" }
    $commonBundle = $dest
    $envState = "copied bundle to $dest"
}

# ---- 4. optional model download / verification ----------------------------------------------
function Find-Python {
    $cands = @()
    if ($env:ROTOIST_PYTHON) { $cands += $env:ROTOIST_PYTHON }
    $cands += (Join-Path $ProgramRoot 'tools\refenv\Scripts\python.exe')
    $cmd = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { $cands += $cmd.Source }
    $cmd = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { $cands += $cmd.Source }
    foreach ($c in $cands) { if ($c -and (Test-Path -LiteralPath $c)) { return $c } }
    return ''
}
$fetchScript = Join-Path $ProgramRoot 'tools\fetch_models.py'
$pyExe = Find-Python
$modelAction = 'quick check'
$fetchSets = @('--set', 'sam31', '--set', 'vitmatte', '--set', 'birefnet', '--set', 'classifier')
$sam3Installed = Test-Path -LiteralPath (Join-Path $modelsDir 'sam3\bpe_simple_vocab_16e6.txt')
if ($WithSam3Text -or $sam3Installed) { $fetchSets += @('--set', 'sam3') }
if ($DownloadModels) {
    if (-not $pyExe) { throw '-DownloadModels needs Python (expected tools\refenv\Scripts\python.exe or python.exe on PATH)' }
    if (-not (Test-Path -LiteralPath $fetchScript)) { throw "missing model fetcher: $fetchScript" }
    Write-Host "[Rotoist] fetching missing/corrupt hosted model files (SHA-256 verified)..."
    $dlSets = @('--set', 'sam31')
    if ($WithSam3Text -or $sam3Installed) { $dlSets += @('--set', 'sam3') }
    & $pyExe $fetchScript --download @dlSets
    if ($LASTEXITCODE -ne 0) { throw "model download/verification failed (exit $LASTEXITCODE); see output above" }
    $modelAction = 'download + SHA-256 verify'
} elseif ($VerifyModels) {
    if (-not $pyExe) { throw '-VerifyModels needs Python (expected tools\refenv\Scripts\python.exe or python.exe on PATH)' }
    if (-not (Test-Path -LiteralPath $fetchScript)) { throw "missing model fetcher: $fetchScript" }
    Write-Host "[Rotoist] verifying model checksums (SHA-256)..."
    & $pyExe $fetchScript --verify --files all @fetchSets
    if ($LASTEXITCODE -ne 0) { throw "model verification failed (exit $LASTEXITCODE); see output above" }
    $modelAction = 'full SHA-256 verify'
}

# ---- 5. install state -----------------------------------------------------------------------
$state = [ordered]@{
    version       = $Version
    installed     = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')
    program_root  = (Fwd $ProgramRoot)
    loader        = (Fwd $loader)
    ofx_mode      = $OfxMode
    ofx_dir       = (Fwd $ofxDir)
    ofx_env_entry = $envEntry
    common_bundle = $commonBundle
    init_marker   = $markerLine
}
Write-Utf8NoBom (Join-Path $loader 'install_state.json') ($state | ConvertTo-Json)

# ---- 6. doctor summary ----------------------------------------------------------------------
$doctor = @()
function Add-Doctor([string]$status, [string]$name, [string]$detail) {
    $script:doctor += [pscustomobject]@{ status = $status; name = $name; detail = $detail }
}

$winDir = Join-Path $bundleDir 'Contents\Win64'
$dllCount = @(Get-ChildItem -LiteralPath $winDir -Filter '*.dll' -File -ErrorAction SilentlyContinue).Count
if ((Test-Path -LiteralPath $ofxBinary) -and (Test-Path -LiteralPath (Join-Path $winDir 'rotoist_ort.dll')) -and $dllCount -ge 30) {
    Add-Doctor 'ok' 'bundle' "$(Fwd $ofxBinary) + $dllCount DLLs"
} else {
    Add-Doctor 'FAIL' 'bundle' "missing Rotoist.ofx / rotoist_ort.dll / DLLs in $winDir"
}

$loaderOk = $true
foreach ($f in 'menu.py', 'rotoist_nuke.py', 'rotoist_simple.py', 'rotoist_selector.py', 'rotoist_plan.py', 'rotoist_monitor.py', 'rotoist_config.json', 'install_state.json') {
    if (-not (Test-Path -LiteralPath (Join-Path $loader $f))) { $loaderOk = $false }
}
Add-Doctor $(if ($loaderOk) { 'ok' } else { 'FAIL' }) 'loader' "$(Fwd $loader)"

$initLines = @(Get-Content -LiteralPath $initPy -Encoding UTF8 -ErrorAction SilentlyContinue)
$markerLines = @($initLines | Where-Object { $_ -match 'Rotoist' -and $_ -match 'pluginAddPath' })
if ($markerLines.Count -eq 1 -and $markerLines[0] -eq $markerLine) {
    Add-Doctor 'ok' 'init.py' "one marked Rotoist line in $(Fwd $initPy)"
} else {
    Add-Doctor 'FAIL' 'init.py' "expected 1 exact Rotoist marker line, found $($markerLines.Count)"
}

if ($OfxMode -eq 'UserEnv') {
    $curEnv = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
    $hasOfx = $false
    if ($curEnv) { foreach ($p in ($curEnv -split ';')) { if ($p.Trim() -and ((NormPath $p) -eq (NormPath $wantOfx))) { $hasOfx = $true } } }
    Add-Doctor $(if ($hasOfx) { 'ok' } else { 'FAIL' }) 'OFX path' "user OFX_PLUGIN_PATH contains $wantOfx"
} else {
    $okCommon = Test-Path -LiteralPath (Join-Path $commonBundle 'Contents\Win64\Rotoist.ofx')
    Add-Doctor $(if ($okCommon) { 'ok' } else { 'FAIL' }) 'OFX path' "$(Fwd $commonBundle)"
}

$ocioPath = Join-Path $ProgramRoot 'config\ocio\studio-config-v4.0.0_aces-v2.0_ocio-v2.5.ocio'
Add-Doctor $(if (Test-Path -LiteralPath $ocioPath) { 'ok' } else { 'WARN' }) 'OCIO config' "$(Fwd $ocioPath)"

$clfPath = Join-Path $modelsDir 'classifier\mobilenet_v3_small.onnx'
$clfLabels = Join-Path $modelsDir 'classifier\imagenet_labels.json'
if ((Test-Path -LiteralPath $clfPath) -and (Test-Path -LiteralPath $clfLabels)) {
    Add-Doctor 'ok' 'classifier' "optional auto-classifier present (models/classifier/mobilenet_v3_small.onnx)"
} else {
    Add-Doctor 'WARN' 'classifier' "optional auto-classifier missing - run tools\\export_classifier_onnx.py (fallback: generic object + geometry)"
}

$manifestPath = Join-Path $modelsDir 'manifest.json'
$modelOk = 0; $modelTotal = 0; $modelMissing = @()
$requiredSets = @{
    sam31    = @('onnx/encoder-fp16-1008.onnx', 'onnx/interactive-1008.onnx', 'onnx/encoder-fp16-504-tracking.onnx', 'onnx/tracking-seed.onnx', 'onnx/tracking-step.onnx', 'onnx/tracking-step-fixed.onnx', 'onnx/weights/backbone-fp16.bin')
    vitmatte = @('vitmatte-small.onnx', 'vitmatte-base.onnx')
    birefnet = @('birefnet_hr_matting_1024.onnx', 'birefnet_hr_matting_1024.onnx.data')
}
$optionalSets = @{
    sam3 = @('sam3_image_encoder_fused_fp16.onnx', 'sam3_language_encoder_fp16.onnx', 'sam3_decoder_fp16.onnx', 'bpe_simple_vocab_16e6.txt')
}
$manifest = $null
if (Test-Path -LiteralPath $manifestPath) {
    try { $manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $manifest = $null }
}
function Test-ModelFile([string]$setName, [string]$rel) {
    $setMeta = if ($script:manifest -and $script:manifest.sets) { $script:manifest.sets.$setName } else { $null }
    $rec = $null
    if ($setMeta -and $setMeta.files) { $rec = $setMeta.files | Where-Object { $_.path -eq $rel } | Select-Object -First 1 }
    $p = Join-Path (Join-Path $script:modelsDir $setName) ($rel -replace '/', '\')
    if ((Test-Path -LiteralPath $p) -and $rec -and ((Get-Item -LiteralPath $p).Length -eq [int64]$rec.size)) { return $true }
    return $false
}
foreach ($setName in @('sam31', 'vitmatte', 'birefnet')) {
    foreach ($rel in $requiredSets[$setName]) {
        $modelTotal++
        if (Test-ModelFile $setName $rel) { $modelOk++ } else { $modelMissing += "$setName/$rel" }
    }
}
if ($modelOk -eq $modelTotal) {
    Add-Doctor 'ok' 'models' "$modelOk/$modelTotal required files present ($modelAction; models dir $(Fwd $modelsDir))"
} else {
    $detail = "$modelOk/$modelTotal required model files present; missing/invalid: $($modelMissing -join ', ')"
    Add-Doctor 'WARN' 'models' ($detail + " - run install_rotoist.ps1 -DownloadModels or install.cmd")
}
$sam3Ok = 0; $sam3Total = 0
foreach ($rel in $optionalSets['sam3']) { $sam3Total++; if (Test-ModelFile 'sam3' $rel) { $sam3Ok++ } }
if ($sam3Ok -eq $sam3Total) {
    Add-Doctor 'ok' 'sam3 (opt)' "$sam3Ok/$sam3Total legacy text-prompt files present"
} else {
    Add-Doctor 'opt' 'sam3 (opt)' "$sam3Ok/$sam3Total legacy SAM 3 text-prompt files (not needed by the simple workflow; install.cmd /Full adds them)"
}

$workerScript = Join-Path $ProgramRoot 'engine\ck_worker.py'
if ($ckFound -and $ckRuntimeOk -and (Test-Path -LiteralPath $workerScript)) {
    Add-Doctor 'ok' 'CorridorKey' "$ckCandidate (python $(Fwd $ckPython), read-only)"
} elseif ($ckFound -and (Test-Path -LiteralPath $workerScript)) {
    Add-Doctor 'WARN' 'CorridorKey' "backend $ckCandidate found but conda python not found (set backend from Nuke menu)"
} else {
    Add-Doctor 'WARN' 'CorridorKey' "2.0 backend not found (ViTMatte/SAM modes work; set via Nodes > Rotoist > Set CorridorKey backend...)"
}

$fails = @($doctor | Where-Object { $_.status -eq 'FAIL' })
$warns = @($doctor | Where-Object { $_.status -eq 'WARN' })
Write-Host "[Rotoist] installed version $Version"
Write-Host "[Rotoist]   loader folder : $(Fwd $loader)"
Write-Host "[Rotoist]   init.py       : $initState"
Write-Host "[Rotoist]   OFX load path : $envState"
Write-Host "[Rotoist]   program root  : $(Fwd $ProgramRoot)"
Write-Host "[Rotoist]   CorridorKey   : $(if ($ckFound) { $ckCandidate + ' (read-only)' } else { 'not detected - optional' })"
Write-Host "[Rotoist] doctor:"
foreach ($d in $doctor) { Write-Host ("[Rotoist]   [{0,-4}] {1,-12} {2}" -f $d.status, $d.name, $d.detail) }
if ($fails.Count -gt 0) {
    Write-Host "[Rotoist] doctor: FAIL ($($fails.Count) failure(s), $($warns.Count) warning(s))"
} elseif ($warns.Count -gt 0) {
    Write-Host "[Rotoist] doctor: PASS ($($warns.Count) warning(s))"
} else {
    Write-Host "[Rotoist] doctor: PASS"
}
Write-Host "[Rotoist] restart Nuke 17.1 -> Nodes > Rotoist > Rotoist (command name 'Rotoist')"
Write-Host "[Rotoist] undo with scripts\uninstall_rotoist.ps1"
if ($fails.Count -gt 0) { exit 1 }
