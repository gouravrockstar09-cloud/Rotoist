# Rotoist one-command installer / bootstrap for Windows + Foundry Nuke 17.1.
#
# Usually launched by install.cmd (in a repo checkout) or Rotoist-Setup.cmd (standalone, downloaded from
# GitHub Releases). It downloads every dependency except Nuke itself:
#   - Rotoist engine bundle (OFX plugin + DLLs + rotoist_cli.exe) from the GitHub release
#   - Python 3.12 helper environment (tools\refenv: numpy, pillow, onnxruntime-gpu; Python installed via winget if missing)
#   - models: exported ONNX package (ViTMatte, BiRefNet guide, classifier) from the release + hosted SAM 3.1 from HF
#     (optional legacy SAM 3 text set with /Full), SHA-256 verified
#   - CorridorKey 2.0 (optional, fetched from Corridor Digital's upstream repos only after licence acceptance)
#   - Nuke loader integration via scripts\install_rotoist.ps1 (loader, init.py marker, OFX_PLUGIN_PATH)
# and finishes with a doctor check. Re-running is idempotent and skips work that is already up to date.
#
# Both "-Flag value" and "/Flag value" styles are accepted (custom parser, see Show-Usage).
# This file is intentionally pure ASCII (Windows PowerShell 5.1 reads BOM-less scripts as ANSI).

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }

$script:Version = '1.3.0'
$script:RepoSlug = 'gouravrockstar09-cloud/Rotoist'
$script:Branch = 'main'
$script:ReleaseTag = 'v1.3.0'
$script:AssetOfx = "Rotoist-$($script:Version)-ofx-bundle.zip"
$script:AssetModels = "Rotoist-$($script:Version)-models-exported.zip"
$script:DefaultReleaseBase = "https://github.com/$($script:RepoSlug)/releases/download/$($script:ReleaseTag)"
$script:CkUpstreamZip = 'https://github.com/nikopueringer/CorridorKey2.0/archive/refs/heads/master.zip'

$script:opts = @{
    Dir = ''; ProgramRoot = ''; OfxMode = 'UserEnv'; CKBackend = ''; NukeUserDir = ''; NukeDir = ''; PythonExe = ''
    ReleaseDir = ''; ReleaseBase = ''; RepoZip = ''; RepoUrl = ''
    Full = $false; WithSam3Text = $false; NoModels = $false; SkipCorridorKey = $false
    AcceptLicenses = $false; AcceptCorridorKeyLicense = $false; Verify = $false; NoPause = $false; Help = $false
    Update = $false; Check = $false; Yes = $false
}

function Write-Info([string]$m) { Write-Host "[Rotoist] $m" }
function Write-Ok([string]$m) { Write-Host "[Rotoist]   [ok] $m" -ForegroundColor Green }
function Write-Warn([string]$m) { Write-Host "[Rotoist]   [warn] $m" -ForegroundColor Yellow }
function Write-Err([string]$m) { Write-Host "[Rotoist]   [ERROR] $m" -ForegroundColor Red }
function Write-Step([string]$m) { Write-Host ""; Write-Host "[Rotoist] === $m ===" -ForegroundColor Cyan }

# Native-command helpers: Windows PowerShell 5.1 turns redirected stderr into terminating errors when
# $ErrorActionPreference is Stop, so all external tools go through these wrappers.
function Invoke-NativeCapture([string]$exe, [string[]]$argList) {
    $oldEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $exe @argList 2>&1 | ForEach-Object { "$_" }
        $code = $LASTEXITCODE
        return [pscustomobject]@{ ExitCode = $code; Output = @($out) }
    } finally { $ErrorActionPreference = $oldEap }
}
function Invoke-NativeLive([string]$exe, [string[]]$argList) {
    $oldEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $exe @argList 2>&1 | ForEach-Object { Write-Host "$_" }
        return $LASTEXITCODE
    } finally { $ErrorActionPreference = $oldEap }
}

function Show-Usage {
    Write-Host @"
Rotoist $($script:Version) - one-command installer (Windows + Foundry Nuke 17.1)

USAGE
  Double-click install.cmd inside the repo, or run Rotoist-Setup.cmd standalone, or:
    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\bootstrap_rotoist.ps1 [options]

  Flags work with '-' or '/' prefixes (e.g. -Full or /Full).

OPTIONS
  -Dir <folder>             Install folder for standalone setup (default: %LOCALAPPDATA%\Rotoist).
                            In a repo checkout the repo folder itself is used.
  -ProgramRoot <folder>     Explicit target folder (same as -Dir; advanced/offline use).
  -Full                     Also install the optional legacy SAM 3 text-prompt models (models\sam3, ~1.7 GB).
  -NoModels                 Skip all model downloads/verification (advanced; Rotoist will not be fully usable).
  -SkipCorridorKey          Do not download/install CorridorKey 2.0 (object modes still work; keying needs it).
  -AcceptCorridorKeyLicense Non-interactive acceptance of the Corridor Key Licence for the CorridorKey download.
  -AcceptLicenses           Non-interactive acceptance of the third-party model licences.
  -CKBackend <folder>       Existing CorridorKey 2.0 backend (read-only use) or target folder for installation.
  -OfxMode <UserEnv|CommonFiles>  OFX load path (default UserEnv; CommonFiles needs write access).
  -Verify                   Run a full SHA-256 verification of the installed models at the end.
  -Update                   Update an existing install in place (same as Rotoist-Update.cmd): checks the GitHub main
                            commit + latest release checksums and updates only what changed, preserving models, cache
                            and CorridorKey. Use -Check to only report what would change; -Yes skips the confirmation.
  -Check                    With -Update (or alone): only check/report available updates; change nothing.
  -Yes                      Non-interactive: accept the update prompt.
  -NoPause                  Do not wait for Enter at the end (scripts/CI).
  -Help                     Show this help and exit.

ADVANCED / OFFLINE TESTING OPTIONS
  -NukeUserDir <folder>     Alternate .nuke folder (default: %USERPROFILE%\.nuke).
  -NukeDir <folder>         Nuke 17.1 folder (default: auto-detect under C:\Program Files\Nuke17.1v2).
  -PythonExe <exe>          Use a specific Python 3.12 interpreter.
  -ReleaseDir <folder>      Use pre-downloaded release assets from a local folder instead of GitHub.
  -ReleaseBase <url>        Alternate release download base URL.
  -RepoZip <path|url>       Alternate Rotoist source archive (used when target folder has no repo files).
  -RepoUrl <url>            Alternate Rotoist source archive URL.

NOTES
  - Requires Foundry Nuke 17.1 (not downloaded), Windows 10/11 x64, internet, ~15 GB disk for all options.
  - Model licences: SAM License (SAM 3.1, optional SAM 3), ViTMatte (MIT code / Apache-2.0 weights),
    BiRefNet (MIT), classifier (torchvision BSD-3, ImageNet-1K trained). Copies land in models\Licenses.
  - CorridorKey 2.0 is NOT redistributed with Rotoist: it is fetched from Corridor Digital's upstream
    GitHub/Hugging Face after you accept the Corridor Key Licence (CC BY-NC-SA 4.0 + additional terms:
    commercial project use allowed; no repackaging/resale/paid access; commercial software integration
    needs a written agreement; entities over US`$20M revenue need paid CK seats - see licenses in the backend).
  - Log file: <install folder>\install.log
"@
}

function Parse-Args {
    $valueKeys = @{
        'dir' = 'Dir'; 'programroot' = 'ProgramRoot'; 'ofxmode' = 'OfxMode'; 'ckbackend' = 'CKBackend'
        'nukeuserdir' = 'NukeUserDir'; 'nukedir' = 'NukeDir'; 'pythonexe' = 'PythonExe'
        'releasedir' = 'ReleaseDir'; 'releasebase' = 'ReleaseBase'; 'repozip' = 'RepoZip'; 'repourl' = 'RepoUrl'
    }
    $switchKeys = @{
        'full' = 'Full'; 'withsam3text' = 'WithSam3Text'; 'withsam3' = 'WithSam3Text'; 'sam3' = 'WithSam3Text'
        'nomodels' = 'NoModels'; 'skipcorridorkey' = 'SkipCorridorKey'; 'skipck' = 'SkipCorridorKey'; 'nock' = 'SkipCorridorKey'
        'acceptlicenses' = 'AcceptLicenses'; 'acceptmodels' = 'AcceptLicenses'; 'acceptmodellicenses' = 'AcceptLicenses'
        'acceptcorridorkeylicense' = 'AcceptCorridorKeyLicense'; 'acceptck' = 'AcceptCorridorKeyLicense'
        'verify' = 'Verify'; 'nopause' = 'NoPause'; 'help' = 'Help'; 'h' = 'Help'; '?' = 'Help'
        'update' = 'Update'; 'check' = 'Check'; 'checkonly' = 'Check'; 'yes' = 'Yes'; 'y' = 'Yes'
    }
    $raw = @($script:rawArgs)
    $i = 0
    while ($i -lt $raw.Count) {
        $tok = [string]$raw[$i]
        if (-not $tok -or ($tok[0] -ne '-' -and $tok[0] -ne '/')) { throw "Unexpected argument: $tok (use -Help for usage)" }
        $body = $tok.TrimStart([char[]]@('-', '/'))
        $eq = $body.IndexOf('=')
        $name = if ($eq -ge 0) { $body.Substring(0, $eq) } else { $body }
        $inlineVal = if ($eq -ge 0) { $body.Substring($eq + 1) } else { $null }
        if (-not $name) { throw "Invalid option: $tok" }
        $lname = $name.ToLowerInvariant()
        if ($valueKeys.ContainsKey($lname)) {
            $val = $inlineVal
            if ($null -eq $val) {
                $i++
                if ($i -ge $raw.Count) { throw "Option $tok requires a value" }
                $val = [string]$raw[$i]
            }
            $script:opts[$valueKeys[$lname]] = $val
        } elseif ($switchKeys.ContainsKey($lname)) {
            $b = $true
            if ($null -ne $inlineVal) { $b = ($inlineVal.ToLowerInvariant() -notin @('0', 'false', 'no', 'off')) }
            $script:opts[$switchKeys[$lname]] = $b
        } else {
            throw "Unknown option: $tok (use -Help for usage)"
        }
        $i++
    }
}

function Format-Size([double]$bytes) {
    if ($bytes -ge 1GB) { return ('{0:N2} GB' -f ($bytes / 1GB)) }
    if ($bytes -ge 1MB) { return ('{0:N1} MB' -f ($bytes / 1MB)) }
    return ('{0:N0} KB' -f ($bytes / 1KB))
}

function Get-Sha256([string]$path) {
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Invoke-Download([string]$url, [string]$dest, [string]$label) {
    $dir = Split-Path -Path $dest -Parent
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    $tmp = "$dest.part"
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
    Write-Host "[Rotoist]   downloading $label ..."
    $ok = $false
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl -and $curl.Source) {
        $oldEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            & $curl.Source -fL --retry 3 --retry-delay 2 --connect-timeout 30 --progress-bar -o $tmp $url
            $curlRc = $LASTEXITCODE
        } finally { $ErrorActionPreference = $oldEap }
        if ($curlRc -eq 0 -and (Test-Path -LiteralPath $tmp) -and ((Get-Item -LiteralPath $tmp).Length -gt 0)) { $ok = $true }
        else { Write-Warn ("curl download failed (exit {0}); trying PowerShell download..." -f $curlRc) }
    }
    if (-not $ok) {
        try {
            Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $tmp -TimeoutSec 3600
        } catch {
            if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
            throw "Download failed: $url ($($_.Exception.Message))"
        }
    }
    if (-not (Test-Path -LiteralPath $tmp) -or ((Get-Item -LiteralPath $tmp).Length -le 0)) { throw "Download failed or empty: $url" }
    Move-Item -LiteralPath $tmp -Destination $dest -Force
}

function Expand-Zip([string]$zip, [string]$destDir, [string]$label) {
    Write-Host "[Rotoist]   extracting $label ..."
    if (-not (Test-Path -LiteralPath $destDir)) { New-Item -ItemType Directory -Force -Path $destDir | Out-Null }
    $tar = Get-Command tar.exe -ErrorAction SilentlyContinue
    if ($tar -and $tar.Source) {
        Push-Location -LiteralPath $destDir
        try {
            $rc = Invoke-NativeLive $tar.Source @('-xf', $zip)
            if ($rc -ne 0) { throw "tar.exe failed extracting $zip (exit $rc)" }
        } finally { Pop-Location }
    } else {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $tmp = "$destDir._extract"
        if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
        [System.IO.Compression.ZipFile]::ExtractToDirectory($zip, $tmp)
        Copy-TreeContents $tmp $destDir
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Copy-TreeContents([string]$src, [string]$dst) {
    if (-not (Test-Path -LiteralPath $dst)) { New-Item -ItemType Directory -Force -Path $dst | Out-Null }
    foreach ($item in @(Get-ChildItem -LiteralPath $src -Force)) {
        $target = Join-Path $dst $item.Name
        if ($item.PSIsContainer) {
            if (-not (Test-Path -LiteralPath $target)) { New-Item -ItemType Directory -Force -Path $target | Out-Null }
            Copy-TreeContents $item.FullName $target
        } else {
            Copy-Item -LiteralPath $item.FullName -Destination $target -Force
        }
    }
}

function Get-Checksums([string]$cacheDir) {
    $file = Join-Path $cacheDir 'checksums.txt'
    if ($script:opts.ReleaseDir) {
        $src = Join-Path $script:opts.ReleaseDir 'checksums.txt'
        if (-not (Test-Path -LiteralPath $src)) { throw "checksums.txt not found in -ReleaseDir: $($script:opts.ReleaseDir)" }
        Copy-Item -LiteralPath $src -Destination $file -Force
    } else {
        $base = if ($script:opts.ReleaseBase) { $script:opts.ReleaseBase.TrimEnd('/') } else { $script:DefaultReleaseBase }
        Invoke-Download "$base/checksums.txt" $file 'checksums.txt'
    }
    $map = @{}
    foreach ($line in @(Get-Content -LiteralPath $file -Encoding UTF8)) {
        if ($line -match '^\s*([0-9a-fA-F]{64})\s+\*?(\S+)\s*$') { $map[$Matches[2]] = $Matches[1].ToLowerInvariant() }
    }
    if ($map.Count -eq 0) { throw "checksums.txt is empty or invalid: $file" }
    return $map
}

function Get-ReleaseAsset([string]$name, [hashtable]$checksums, [string]$cacheDir) {
    if (-not $checksums.ContainsKey($name)) { throw "release checksums.txt has no entry for $name" }
    $want = [string]$checksums[$name]
    $dest = Join-Path $cacheDir $name
    if (Test-Path -LiteralPath $dest) {
        $got = Get-Sha256 $dest
        if ($got -eq $want) { Write-Ok "$name already downloaded (sha256 ok)"; return $dest }
        Write-Warn "$name cached file failed SHA-256 check - downloading again"
        Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue
    }
    if ($script:opts.ReleaseDir) {
        $src = Join-Path $script:opts.ReleaseDir $name
        if (-not (Test-Path -LiteralPath $src)) { throw "release asset not found in -ReleaseDir: $src" }
        Write-Host "[Rotoist]   copying $name from $($script:opts.ReleaseDir) ..."
        $tmp = "$dest.part"
        Copy-Item -LiteralPath $src -Destination $tmp -Force
        $got = Get-Sha256 $tmp
        if ($got -ne $want) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue; throw "SHA-256 mismatch for $name (expected $want, got $got)" }
        Move-Item -LiteralPath $tmp -Destination $dest -Force
    } else {
        $base = if ($script:opts.ReleaseBase) { $script:opts.ReleaseBase.TrimEnd('/') } else { $script:DefaultReleaseBase }
        Invoke-Download "$base/$name" $dest $name
        $got = Get-Sha256 $dest
        if ($got -ne $want) { Remove-Item -LiteralPath $dest -Force -ErrorAction SilentlyContinue; throw "SHA-256 mismatch for $name (expected $want, got $got)" }
    }
    Write-Ok "$name sha256 ok ($(Format-Size (Get-Item -LiteralPath $dest).Length))"
    return $dest
}

function Find-NukeDir([string]$override) {
    $cands = @()
    if ($override) { $cands += $override }
    if ($env:ROTOIST_NUKE_DIR) { $cands += $env:ROTOIST_NUKE_DIR }
    $cands += 'C:\Program Files\Nuke17.1v2'
    if (Test-Path -LiteralPath 'C:\Program Files') {
        foreach ($d in @(Get-ChildItem -LiteralPath 'C:\Program Files' -Directory -Filter 'Nuke17.1*' -ErrorAction SilentlyContinue)) { $cands += $d.FullName }
    }
    foreach ($c in $cands) {
        if ($c -and (Test-Path -LiteralPath (Join-Path $c 'Nuke17.1.exe'))) { return (Resolve-Path -LiteralPath $c).Path.TrimEnd('\') }
    }
    return ''
}

function Test-Python312([string]$exe) {
    if (-not $exe -or -not (Test-Path -LiteralPath $exe)) { return $false }
    try {
        $r = Invoke-NativeCapture $exe @('-c', "import sys; print('%d.%d' % sys.version_info[:2])")
        if ($r.ExitCode -eq 0 -and (($r.Output -join "`n").Trim() -eq '3.12')) { return $true }
    } catch { }
    return $false
}

function Find-Python312([string]$override) {
    $cands = @()
    if ($override) { $cands += $override }
    if ($env:ROTOIST_PYTHON) { $cands += $env:ROTOIST_PYTHON }
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py -and $py.Source) {
        try {
            $r = Invoke-NativeCapture $py.Source @('-3.12', '-c', "import sys; print(sys.executable)")
            if ($r.ExitCode -eq 0 -and $r.Output.Count -gt 0) { $cands += ([string]$r.Output[0]).Trim() }
        } catch { }
    }
    if ($env:LOCALAPPDATA) { $cands += (Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe') }
    $cands += 'C:\Python312\python.exe'
    $cands += 'C:\Program Files\Python312\python.exe'
    $py = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($py -and $py.Source) { $cands += $py.Source }
    foreach ($c in $cands) {
        if (Test-Python312 $c) { return $c }
    }
    return ''
}

function Ensure-Python312([string]$override) {
    $py = Find-Python312 $override
    if ($py) { return $py }
    Write-Warn "Python 3.12 not found - trying to install Python 3.12 (user scope) with winget ..."
    $wg = Get-Command winget.exe -ErrorAction SilentlyContinue
    if ($wg -and $wg.Source) {
        try { $null = Invoke-NativeLive $wg.Source @('install', '--id', 'Python.Python.3.12', '-e', '--scope', 'user', '--silent', '--accept-package-agreements', '--accept-source-agreements') } catch { }
        $py = Find-Python312 $override
    }
    if ($py) { return $py }
    throw "Python 3.12 is required but could not be found or installed automatically. Install Python 3.12 from https://www.python.org/downloads/ and re-run install.cmd (or pass -PythonExe <python.exe>)."
}

function Ensure-RepoFiles([string]$ProgramRoot, [string]$cacheDir) {
    $markers = @(
        'nuke\rotoist_simple.py', 'scripts\install_rotoist.ps1', 'tools\fetch_models.py',
        'engine\ck_worker.py', 'models\manifest.json', 'licenses\models\SAM-LICENSE.txt',
        'tools\requirements-runtime.txt', 'tools\build_model_manifest.py'
    )
    $missing = @($markers | Where-Object { -not (Test-Path -LiteralPath (Join-Path $ProgramRoot $_)) })
    if ($missing.Count -eq 0) { return $false }
    Write-Step "2/8 Getting Rotoist source files"
    Write-Info "target folder: $ProgramRoot"
    $zip = Join-Path $cacheDir "Rotoist-$($script:Branch).zip"
    if ($script:opts.RepoZip) {
        $src = $script:opts.RepoZip
        if ($src -match '^https?://') {
            Invoke-Download $src $zip 'Rotoist source archive'
        } elseif (Test-Path -LiteralPath $src) {
            Copy-Item -LiteralPath $src -Destination $zip -Force
        } else { throw "-RepoZip not found: $src" }
    } else {
        $url = if ($script:opts.RepoUrl) { $script:opts.RepoUrl } else { "https://github.com/$($script:RepoSlug)/archive/refs/heads/$($script:Branch).zip" }
        Invoke-Download $url $zip 'Rotoist source archive'
    }
    $tmp = Join-Path $cacheDir 'repo_extract'
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    Expand-Zip $zip $tmp 'Rotoist source'
    $top = @(Get-ChildItem -LiteralPath $tmp -Directory -ErrorAction SilentlyContinue) | Select-Object -First 1
    if (-not $top) { throw "Rotoist source archive has no top-level folder: $zip" }
    Copy-TreeContents $top.FullName $ProgramRoot
    foreach ($rel in $markers) {
        if (-not (Test-Path -LiteralPath (Join-Path $ProgramRoot $rel))) { throw "Rotoist source archive is incomplete (missing $rel): $zip" }
    }
    Write-Ok "Rotoist source files ready"
    return $true
}

function Ensure-HelperEnv([string]$ProgramRoot, [string]$py312) {
    Write-Step "5/8 Python 3.12 helper environment (tools\refenv)"
    $refenv = Join-Path $ProgramRoot 'tools\refenv'
    $refpy = Join-Path $refenv 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $refpy)) {
        Write-Info "creating virtual environment: $refenv"
        if (Test-Path -LiteralPath $refenv) { Remove-Item -LiteralPath $refenv -Recurse -Force -ErrorAction SilentlyContinue }
        New-Item -ItemType Directory -Force -Path (Split-Path $refenv -Parent) | Out-Null
        $rc = Invoke-NativeLive $py312 @('-m', 'venv', $refenv)
        if ($rc -ne 0 -or -not (Test-Path -LiteralPath $refpy)) { throw "failed to create Python venv at $refenv (exit $rc)" }
    }
    $req = Join-Path $ProgramRoot 'tools\requirements-runtime.txt'
    if (-not (Test-Path -LiteralPath $req)) { throw "missing requirements file: $req" }
    $want = Get-Sha256 $req
    $marker = Join-Path $refenv '.rotoist-runtime.sha256'
    $have = if (Test-Path -LiteralPath $marker) { (Get-Content -LiteralPath $marker -Raw -ErrorAction SilentlyContinue).Trim() } else { '' }
    $probeRes = Invoke-NativeCapture $refpy @('-c', 'import numpy, PIL, onnxruntime')
    $importOk = ($probeRes.ExitCode -eq 0)
    if ($have -eq $want -and $importOk) {
        # up to date (requirements unchanged and imports work)
    } else {
        # requirements changed or imports missing: run pip install so changed packages are actually installed
        $pipOk = ((Invoke-NativeCapture $refpy @('-m', 'pip', '--version')).ExitCode -eq 0)
        if (-not $pipOk) {
            Write-Info "bootstrapping pip in helper environment ..."
            $null = Invoke-NativeCapture $refpy @('-m', 'ensurepip', '--upgrade', '--default-pip')
            $pipOk = ((Invoke-NativeCapture $refpy @('-m', 'pip', '--version')).ExitCode -eq 0)
        }
        if (-not $pipOk) {
            Write-Info "recreating helper environment (pip missing): $refenv"
            Remove-Item -LiteralPath $refenv -Recurse -Force -ErrorAction SilentlyContinue
            $rc = Invoke-NativeLive $py312 @('-m', 'venv', $refenv)
            if ($rc -ne 0 -or -not (Test-Path -LiteralPath $refpy)) { throw "failed to recreate Python venv at $refenv (exit $rc)" }
        }
        Write-Info "installing helper packages (numpy, pillow, onnxruntime-gpu) ..."
        $rc = Invoke-NativeLive $refpy @('-m', 'pip', 'install', '--disable-pip-version-check', '--upgrade', 'pip')
        if ($rc -ne 0) { throw "pip upgrade failed (exit $rc)" }
        $rc = Invoke-NativeLive $refpy @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', $req)
        if ($rc -ne 0) { throw "pip install failed for $req (exit $rc)" }
        $probeRes = Invoke-NativeCapture $refpy @('-c', 'import numpy, PIL, onnxruntime')
        if ($probeRes.ExitCode -ne 0) { throw "helper environment validation failed: $($probeRes.Output -join ' | ')" }
        Set-Content -LiteralPath $marker -Value $want -Encoding ASCII
    }
    $verRes = Invoke-NativeCapture $refpy @('-c', "import numpy, PIL, onnxruntime; print('numpy', numpy.__version__, '| pillow', PIL.__version__, '| onnxruntime', onnxruntime.__version__)")
    Write-Ok "helper environment ready: $refpy ($(($verRes.Output -join ' ').Trim()))"
    return $refpy
}

function Test-ModelRecords([string]$ProgramRoot, [string[]]$setNames) {
    $manifestPath = Join-Path $ProgramRoot 'models\manifest.json'
    if (-not (Test-Path -LiteralPath $manifestPath)) { return $false }
    try { $m = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { return $false }
    foreach ($set in $setNames) {
        $meta = $m.sets.$set
        if (-not $meta) { return $false }
        foreach ($f in @($meta.files)) {
            $p = Join-Path (Join-Path $ProgramRoot ('models\' + $set)) ([string]$f.path -replace '/', '\')
            if (-not (Test-Path -LiteralPath $p)) { return $false }
            if ((Get-Item -LiteralPath $p).Length -ne [int64]$f.size) { return $false }
        }
    }
    return $true
}

function Copy-ModelLicenses([string]$ProgramRoot) {
    $dst = Join-Path $ProgramRoot 'models\Licenses'
    $dstModels = Join-Path $dst 'models'
    New-Item -ItemType Directory -Force -Path $dstModels | Out-Null
    $srcModels = Join-Path $ProgramRoot 'licenses\models'
    if (Test-Path -LiteralPath $srcModels) { Copy-Item -Path (Join-Path $srcModels '*') -Destination $dstModels -Recurse -Force }
    foreach ($f in 'classifier-torchvision-LICENSE.txt') {
        $p = Join-Path $ProgramRoot "licenses\$f"
        if (Test-Path -LiteralPath $p) { Copy-Item -LiteralPath $p -Destination $dst -Force }
    }
    foreach ($f in 'LICENSE', 'NOTICE', 'THIRD_PARTY_NOTICES.md') {
        $p = Join-Path $ProgramRoot $f
        if (Test-Path -LiteralPath $p) {
            $name = if ($f -eq 'LICENSE') { 'Rotoist-LICENSE.txt' } else { $f }
            Copy-Item -LiteralPath $p -Destination (Join-Path $dst $name) -Force
        }
    }
    $readmeSrc = Join-Path $ProgramRoot 'licenses\models\README.txt'
    if (Test-Path -LiteralPath $readmeSrc) { Copy-Item -LiteralPath $readmeSrc -Destination (Join-Path $dst 'README.txt') -Force }
}

function Invoke-FetchModels([string]$py, [string]$ProgramRoot, [string[]]$extraArgs) {
    $script = Join-Path $ProgramRoot 'tools\fetch_models.py'
    if (-not (Test-Path -LiteralPath $script)) { throw "missing model fetcher: $script" }
    $r = Invoke-NativeCapture $py (@($script) + $extraArgs)
    foreach ($line in $r.Output) { Write-Host "[Rotoist]   $line" }
    if ($r.ExitCode -ne 0) { throw "fetch_models.py failed (exit $($r.ExitCode)): $($extraArgs -join ' ')" }
}

function Test-SamSetReady([string]$py, [string]$ProgramRoot, [string]$setName) {
    $script = Join-Path $ProgramRoot 'tools\fetch_models.py'
    $r = Invoke-NativeCapture $py @($script, '--verify', '--files', 'all', '--quick', '--set', $setName)
    return ($r.ExitCode -eq 0)
}

function Test-CkBackendCode([string]$p) {
    return [bool]($p -and (Test-Path -LiteralPath (Join-Path $p 'corridorkey\runtime.py')))
}

function Find-CkPython([string]$backend) {
    if (-not $backend) { return '' }
    $cands = @(
        (Join-Path $backend '_conda\envs\corridorkey\python.exe'),
        (Join-Path $backend '_conda\envs\corridorkey\Scripts\python.exe'),
        (Join-Path $backend '_conda\python.exe'),
        (Join-Path $backend '_conda\Scripts\python.exe'),
        (Join-Path $backend 'venv\Scripts\python.exe'),
        (Join-Path $backend '.venv\Scripts\python.exe')
    )
    foreach ($c in $cands) { if (Test-Path -LiteralPath $c) { return $c } }
    $envs = Join-Path $backend '_conda\envs'
    if (Test-Path -LiteralPath $envs) {
        foreach ($d in @(Get-ChildItem -LiteralPath $envs -Directory -ErrorAction SilentlyContinue)) {
            foreach ($rel in @('python.exe', 'Scripts\python.exe')) {
                $p = Join-Path $d.FullName $rel
                if (Test-Path -LiteralPath $p) { return $p }
            }
        }
    }
    return ''
}

function Test-CkWeights([string]$p) {
    if (-not $p) { return $false }
    $files = @(
        'weights\corridorkey_v2.safetensors',
        'weights\foundation_stats.safetensors',
        'vfms\moge\model.pt',
        'vfms\rvm\pretrain_rvm_small16_256_204031069.npz',
        'vfms\cradio\C-RADIOv4-SO400M\model.safetensors'
    )
    foreach ($rel in $files) {
        $f = Join-Path $p $rel
        if (-not (Test-Path -LiteralPath $f)) { return $false }
        if ((Get-Item -LiteralPath $f).Length -le 1024) { return $false }
    }
    return $true
}

function Test-CkComplete([string]$p) {
    return ([bool]((Test-CkBackendCode $p) -and (Test-CkWeights $p) -and ((Find-CkPython $p) -ne '')))
}

function Find-ExistingCk([string]$ProgramRoot, [string]$NukeUserDir) {
    $tries = @()
    if ($env:ROTOIST_CK_BACKEND) { $tries += $env:ROTOIST_CK_BACKEND }
    $cfgPaths = @()
    if ($NukeUserDir) { $cfgPaths += (Join-Path $NukeUserDir 'Rotoist\rotoist_config.json') }
    if ($env:USERPROFILE) { $cfgPaths += (Join-Path $env:USERPROFILE '.nuke\Rotoist\rotoist_config.json') }
    foreach ($cfgp in $cfgPaths) {
        if (Test-Path -LiteralPath $cfgp) {
            try {
                $cfg = Get-Content -LiteralPath $cfgp -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($cfg.corridorkey_backend) { $tries += [string]$cfg.corridorkey_backend }
            } catch { }
        }
    }
    $tries += (Join-Path $ProgramRoot 'third_party\CorridorKey2.0')
    $tries += (Join-Path (Split-Path $ProgramRoot -Parent) 'CorridorKey\CorridorKey2.0')
    if ($env:USERPROFILE) { $tries += (Join-Path $env:USERPROFILE 'CorridorKey\CorridorKey2.0') }
    $tries += 'C:\CorridorKey\CorridorKey2.0'
    foreach ($t in $tries) {
        if ($t -and (Test-CkComplete $t)) { return (Resolve-Path -LiteralPath $t).Path.TrimEnd('\') }
    }
    return ''
}

function Install-CkCode([string]$target, [string]$cacheDir) {
    if (Test-CkBackendCode $target) { return }
    if (Test-Path -LiteralPath $target) {
        $items = @(Get-ChildItem -LiteralPath $target -Force -ErrorAction SilentlyContinue)
        if ($items.Count -gt 0) { throw "CorridorKey target exists but is not a CorridorKey 2.0 backend (corridorkey\runtime.py missing): $target" }
    }
    Write-Info "downloading CorridorKey 2.0 source from upstream GitHub (nikopueringer/CorridorKey2.0) ..."
    $zip = Join-Path $cacheDir 'CorridorKey2.0-master.zip'
    if (-not (Test-Path -LiteralPath $zip)) {
        Invoke-Download $script:CkUpstreamZip $zip 'CorridorKey 2.0 source (upstream GitHub)'
    }
    $tmp = Join-Path $cacheDir 'ck_extract'
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }
    try {
        Expand-Zip $zip $tmp 'CorridorKey 2.0 source'
    } catch {
        Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
        throw "could not extract CorridorKey source archive (removed cache, re-run to retry): $($_.Exception.Message)"
    }
    $top = @(Get-ChildItem -LiteralPath $tmp -Directory -ErrorAction SilentlyContinue | Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName 'corridorkey\runtime.py') }) | Select-Object -First 1
    if (-not $top) { throw "CorridorKey source archive did not contain corridorkey/runtime.py: $zip" }
    if (-not (Test-Path -LiteralPath $target)) { New-Item -ItemType Directory -Force -Path $target | Out-Null }
    Copy-TreeContents $top.FullName $target
    if (-not (Test-CkBackendCode $target)) { throw "CorridorKey source extraction failed: $target" }
    Write-Ok "CorridorKey 2.0 source ready: $target"
}

function Install-CkPythonDeps([string]$ckpy, [string]$target, [string]$cacheDir) {
    $markers = Join-Path $cacheDir 'markers'
    New-Item -ItemType Directory -Force -Path $markers | Out-Null
    $reqPath = Join-Path $target 'requirements.txt'
    if (-not (Test-Path -LiteralPath $reqPath)) { throw "CorridorKey requirements.txt missing: $reqPath" }
    $reqText = Get-Content -LiteralPath $reqPath -Raw -Encoding UTF8
    $key = (Get-Sha256 $reqPath) + '|' + (Get-Sha256 (Join-Path $target 'corridorkey\runtime.py'))
    $tag = ($target.ToLowerInvariant() -replace '[^a-z0-9]', '_')
    $marker = Join-Path $markers ("ckpip_" + $tag + ".txt")
    $have = if (Test-Path -LiteralPath $marker) { (Get-Content -LiteralPath $marker -Raw -ErrorAction SilentlyContinue).Trim() } else { '' }
    $importCode = "import torch, torchvision, transformers, cv2, timm, safetensors, huggingface_hub, einops, scipy, PIL, utils3d; print(torch.__version__)"
    $probeRes = Invoke-NativeCapture $ckpy @('-c', $importCode)
    $sanity = ($probeRes.ExitCode -eq 0)
    if ($have -eq $key -and $sanity) { Write-Ok "CorridorKey Python dependencies up to date"; return }
    Write-Info "installing CorridorKey Python dependencies (PyTorch CUDA 12.8 + requirements; several GB, one time) ..."
    $rc = Invoke-NativeLive $ckpy @('-m', 'pip', 'install', '--disable-pip-version-check', '--upgrade', 'pip')
    if ($rc -ne 0) { throw "CorridorKey pip upgrade failed (exit $rc)" }
    $rc = Invoke-NativeLive $ckpy @('-m', 'pip', 'install', '--disable-pip-version-check', 'torch==2.9.1', 'torchvision==0.24.1', '--index-url', 'https://download.pytorch.org/whl/cu128', '--extra-index-url', 'https://pypi.org/simple')
    if ($rc -ne 0) { throw "PyTorch install failed (exit $rc)" }
    $filtered = New-Object System.Collections.Generic.List[string]
    $gitPkgs = @()
    foreach ($line in ($reqText -split "`r?`n")) {
        if ($line -match '^\s*#') { $filtered.Add($line); continue }
        if ($line -match '^\s*([A-Za-z0-9_.-]+)\s*@\s*git\+https://github\.com/([^/\s]+)/([^/@\s]+?)(?:\.git)?@([0-9a-fA-F]{7,40})\s*$') {
            $gitPkgs += [pscustomobject]@{ name = $Matches[1]; owner = $Matches[2]; repo = $Matches[3]; sha = $Matches[4] }
        } elseif ($line.Trim()) { $filtered.Add($line) }
    }
    $tmpReq = Join-Path $markers ("ck_requirements_filtered_" + [guid]::NewGuid().ToString('N') + ".txt")
    Set-Content -LiteralPath $tmpReq -Value ($filtered -join "`r`n") -Encoding UTF8
    $rc = Invoke-NativeLive $ckpy @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', $tmpReq)
    Remove-Item -LiteralPath $tmpReq -Force -ErrorAction SilentlyContinue
    if ($rc -ne 0) { throw "CorridorKey requirements install failed (exit $rc)" }
    foreach ($gp in $gitPkgs) {
        $zip = Join-Path $cacheDir ("pkg-" + $gp.repo + "-" + $gp.sha + ".zip")
        $url = "https://github.com/$($gp.owner)/$($gp.repo)/archive/$($gp.sha).zip"
        if (-not (Test-Path -LiteralPath $zip)) { Invoke-Download $url $zip "$($gp.name) source archive" }
        $ext = Join-Path $cacheDir ("pkg_" + $gp.repo)
        if (Test-Path -LiteralPath $ext) { Remove-Item -LiteralPath $ext -Recurse -Force }
        Expand-Zip $zip $ext $gp.name
        $top = @(Get-ChildItem -LiteralPath $ext -Directory -ErrorAction SilentlyContinue) | Select-Object -First 1
        if (-not $top) { throw "package archive has no top-level folder: $zip" }
        $rc = Invoke-NativeLive $ckpy @('-m', 'pip', 'install', '--disable-pip-version-check', $top.FullName)
        if ($rc -ne 0) { throw "failed to install $($gp.name) from source archive (exit $rc)" }
    }
    $probeRes = Invoke-NativeCapture $ckpy @('-c', $importCode)
    if ($probeRes.ExitCode -ne 0) { throw "CorridorKey Python environment validation failed: $($probeRes.Output -join ' | ')" }
    Set-Content -LiteralPath $marker -Value $key -Encoding ASCII
    Write-Ok "CorridorKey Python dependencies installed (torch $(($probeRes.Output -join ' ').Trim()))"
}

function Install-CorridorKeyBackend([string]$target, [string]$py312, [string]$cacheDir) {
    Install-CkCode $target $cacheDir
    $envDir = Join-Path $target '_conda\envs\corridorkey'
    $ckpy = Join-Path $envDir 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $ckpy)) {
        if (Test-Path -LiteralPath $envDir) { Remove-Item -LiteralPath $envDir -Recurse -Force -ErrorAction SilentlyContinue }
        New-Item -ItemType Directory -Force -Path (Split-Path $envDir -Parent) | Out-Null
        Write-Info "creating CorridorKey Python 3.12 environment: $envDir"
        $rc = Invoke-NativeLive $py312 @('-m', 'venv', $envDir)
        if ($rc -ne 0 -or -not (Test-Path -LiteralPath $ckpy)) { throw "failed to create CorridorKey venv at $envDir (exit $rc)" }
    }
    Install-CkPythonDeps $ckpy $target $cacheDir
    if (-not (Test-CkWeights $target)) {
        $dl = Join-Path $target 'scripts\download_weights.py'
        if (-not (Test-Path -LiteralPath $dl)) { throw "CorridorKey download_weights.py missing: $dl" }
        Write-Info "downloading CorridorKey 2.0 weights and foundation models from upstream (~5 GB, one time) ..."
        Push-Location -LiteralPath $target
        try { $rc = Invoke-NativeLive $ckpy @($dl) } finally { Pop-Location }
        if ($rc -ne 0) { throw "CorridorKey weights download failed (exit $rc)" }
        if (-not (Test-CkWeights $target)) { throw "CorridorKey weights download finished but required weight files are missing under $target" }
        Write-Ok "CorridorKey weights downloaded from upstream"
    } else {
        Write-Ok "CorridorKey weights already present"
    }
    if (-not (Test-CkComplete $target)) { throw "CorridorKey installation did not complete: $target" }
    return (Find-CkPython $target)
}

function Confirm-ModelLicenses([bool]$includeSam3) {
    if ($script:opts.NoModels) { return }
    Write-Host ""
    Write-Host "[Rotoist] Third-party model licences (required to download models):"
    Write-Host "  - SAM 3.1 (models\sam31): Meta SAM License (19 Nov 2025). Commercial use allowed; redistribution requires"
    Write-Host "    the licence copy and compliance with the SAM Agreement (trade-control/end-use restrictions; no reverse engineering)."
    Write-Host "  - ViTMatte (models\vitmatte): code MIT (Hust Vision Lab); Hugging Face model cards declare Apache-2.0 for the"
    Write-Host "    weights; trained on Composition-1k / Distinctions-646 research datasets."
    Write-Host "  - BiRefNet HR-matting guide (models\birefnet): MIT (Copyright 2024 ZhengPeng)."
    Write-Host "  - Classifier (models\classifier): torchvision BSD-3-Clause; weights trained on ImageNet-1K (research/benchmark terms)."
    Write-Host "  - Full copies: THIRD_PARTY_NOTICES.md, licenses\models\, models\Licenses\ (copied during install)."
    if ($includeSam3) {
        Write-Host "  - Optional legacy SAM 3 text-prompt set (models\sam3, ~1.7 GB): Meta SAM License."
    }
    if ($script:opts.AcceptLicenses) { Write-Ok "model licences accepted (-AcceptLicenses)"; return }
    if ([Console]::IsInputRedirected) {
        throw "Model licence acceptance is required in a non-interactive session: re-run with -AcceptLicenses."
    }
    $ans = Read-Host "Type Y to accept these model licences and continue (anything else aborts)"
    if (-not ([string]$ans).Trim().ToLowerInvariant().StartsWith('y')) { throw "Model licences were declined - installation aborted." }
    Write-Ok "model licences accepted"
}

function Confirm-CorridorKeyInstall([string]$target) {
    Write-Host ""
    Write-Host "[Rotoist] CorridorKey 2.0 (optional, downloaded from upstream; NOT redistributed with Rotoist):"
    Write-Host "  Corridor Key Licence 2.0 (Copyright Corridor Digital LLC) = CC BY-NC-SA 4.0 + additional terms:"
    Write-Host "    * commercial project use IS allowed and the images/video you produce are yours;"
    Write-Host "    * no repackaging/redistribution/sublicense/resale of the tool or weights; no charging for access;"
    Write-Host "      no paid API/inference services;"
    Write-Host "    * released derivatives must be free of charge and use the same licence, keeping the CorridorKey name;"
    Write-Host "    * commercial software integration needs a separate written agreement (contact@corridordigital.com);"
    Write-Host "    * legal entities over US`$20,000,000 revenue in the last fiscal year need a paid CorridorKey seat per user."
    Write-Host "  Full text: LICENSE in the backend folder / https://github.com/nikopueringer/CorridorKey2.0"
    Write-Host "  Install target: $target  (~3 GB code/env + ~5 GB weights; NVIDIA GPU required)"
    if ($script:opts.AcceptCorridorKeyLicense) { Write-Ok "Corridor Key Licence accepted (-AcceptCorridorKeyLicense)"; return $true }
    if ([Console]::IsInputRedirected) {
        Write-Warn "non-interactive session without -AcceptCorridorKeyLicense: skipping CorridorKey 2.0 (object modes still work)"
        return $false
    }
    $ans = Read-Host "Type Y to accept the Corridor Key Licence and install CorridorKey 2.0 from upstream (Enter/N skips)"
    if (([string]$ans).Trim().ToLowerInvariant().StartsWith('y')) { return $true }
    return $false
}

function Invoke-InstallRotoist([string]$ProgramRoot, [string]$OfxMode, [string]$NukeUserDir, [string]$CkBackend, [bool]$WithSam3Text) {
    Write-Step "7/8 Registering Rotoist in Nuke (loader, init.py, OFX_PLUGIN_PATH)"
    $script = Join-Path $ProgramRoot 'scripts\install_rotoist.ps1'
    if (-not (Test-Path -LiteralPath $script)) { throw "missing installer script: $script" }
    $a = @('-ProgramRoot', $ProgramRoot, '-OfxMode', $OfxMode)
    if ($NukeUserDir) { $a += @('-NukeUserDir', $NukeUserDir) }
    if ($CkBackend) { $a += @('-CKBackend', $CkBackend) }
    if ($WithSam3Text) { $a += '-WithSam3Text' }
    $r = Invoke-NativeCapture 'powershell.exe' (@('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $script) + $a)
    foreach ($line in $r.Output) { Write-Host $line }
    if ($r.ExitCode -ne 0) { throw "Rotoist Nuke loader install failed (exit $($r.ExitCode))" }
}

function Test-RotoistCli([string]$ProgramRoot, [string]$NukeDir) {
    $cands = @(
        (Join-Path $ProgramRoot 'dist\ofx\Rotoist.ofx.bundle\Contents\Win64\rotoist_cli.exe'),
        (Join-Path $ProgramRoot 'build\core\bin\Release\rotoist_cli.exe'),
        (Join-Path $ProgramRoot 'bin\rotoist_cli.exe')
    )
    $cli = $cands | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    if (-not $cli) { Write-Warn "rotoist_cli.exe not found (checked bundle and build folder)"; return $false }
    $oldPath = $env:PATH
    try {
        $env:PATH = "$NukeDir;$oldPath"
        $r = Invoke-NativeCapture $cli @('doctor')
    } finally { $env:PATH = $oldPath }
    foreach ($line in $r.Output) { Write-Host "[Rotoist]   $line" }
    return ($r.ExitCode -eq 0)
}

function Wait-BeforeExit {
    if ($script:opts.NoPause -or $script:opts.Help) { return }
    if ([Console]::IsInputRedirected) { return }
    try { Read-Host "Press Enter to close" | Out-Null } catch { }
}


# =====================================================================================================
# updater (-Update / -Check)
# =====================================================================================================
function Get-UpdateInstallRoot {
    $cand = ''
    if ($script:opts.ProgramRoot) { $cand = $script:opts.ProgramRoot }
    elseif ($script:opts.Dir) { $cand = $script:opts.Dir }
    elseif ($env:ROTOIST_DIR) { $cand = $env:ROTOIST_DIR }
    else {
        $nukeUser = if ($script:opts.NukeUserDir) { $script:opts.NukeUserDir } else { Join-Path $env:USERPROFILE '.nuke' }
        $cfg = Join-Path (Join-Path $nukeUser 'Rotoist') 'rotoist_config.json'
        if (Test-Path -LiteralPath $cfg) {
            try {
                $j = Get-Content -LiteralPath $cfg -Raw -Encoding UTF8 | ConvertFrom-Json
                if ($j.program_root) { $cand = [string]$j.program_root }
            } catch { }
        }
        if (-not $cand) {
            $local = Join-Path $env:LOCALAPPDATA 'Rotoist'
            if (Test-Path -LiteralPath $local) { $cand = $local }
        }
    }
    if (-not $cand) { $cand = Join-Path $env:LOCALAPPDATA 'Rotoist' }
    if (-not [IO.Path]::IsPathRooted($cand)) { $cand = Join-Path (Get-Location).Path $cand }
    return [IO.Path]::GetFullPath($cand).TrimEnd('\')
}

function Read-UpdateMarker([string]$path) {
    if (Test-Path -LiteralPath $path) { return (Get-Content -LiteralPath $path -Raw -ErrorAction SilentlyContinue).Trim() }
    return ''
}

function Write-UpdateMarker([string]$path, [string]$value) {
    $dir = Split-Path -Path $path -Parent
    if ($dir -and -not (Test-Path -LiteralPath $dir)) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
    Set-Content -LiteralPath $path -Value $value -Encoding ASCII
}

function Read-UpdateChecksums([string]$path) {
    $map = @{}
    if (-not (Test-Path -LiteralPath $path)) { throw "checksums file not found: $path" }
    foreach ($line in @(Get-Content -LiteralPath $path -Encoding UTF8)) {
        if ($line -match '^\s*([0-9a-fA-F]{64})\s+\*?(\S+)\s*$') { $map[$Matches[2]] = $Matches[1].ToLowerInvariant() }
    }
    if ($map.Count -eq 0) { throw "checksums file is empty or invalid: $path" }
    return $map
}

function Save-UpdateAsset([string]$name, [string]$localPath, [string]$url, [string]$wantSha, [string]$cacheDir) {
    $dest = Join-Path $cacheDir $name
    if ((Test-Path -LiteralPath $dest) -and ((Get-Sha256 $dest) -eq $wantSha)) {
        Write-Ok "$name already in update cache (sha256 ok)"
        return $dest
    }
    $tmp = "$dest.part"
    if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue }
    if ($localPath -and (Test-Path -LiteralPath $localPath)) {
        Write-Info "copying $name from $localPath ..."
        Copy-Item -LiteralPath $localPath -Destination $tmp -Force
    } else {
        if (-not $url) { throw "no download URL for $name" }
        Invoke-Download $url $tmp "update $name"
    }
    $got = Get-Sha256 $tmp
    if ($got -ne $wantSha) {
        Remove-Item -LiteralPath $tmp -Force -ErrorAction SilentlyContinue
        throw "SHA-256 mismatch for ${name}: expected $wantSha got $got"
    }
    Move-Item -LiteralPath $tmp -Destination $dest -Force
    Write-Ok "$name sha256 ok ($(Format-Size (Get-Item -LiteralPath $dest).Length))"
    return $dest
}

function Copy-UpdateBackup([string]$ProgramRoot, [string]$srcRoot, [string]$backupDir, [string]$direction) {
    # direction 'backup': copy current files that exist in srcRoot into backupDir
    # direction 'restore': copy backupDir back over ProgramRoot
    $skip = @('cache', 'dist', 'third_party', 'release', 'build', 'models')
    if ($direction -eq 'backup') {
        New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
        foreach ($item in @(Get-ChildItem -LiteralPath $srcRoot -Force)) {
            $name = $item.Name
            if ($skip -contains $name) { continue }
            $dst = Join-Path $backupDir $name
            $cur = Join-Path $ProgramRoot $name
            if ($item.PSIsContainer) {
                if ($name -eq 'tools') {
                    New-Item -ItemType Directory -Force -Path $dst | Out-Null
                    foreach ($ch in @(Get-ChildItem -LiteralPath $cur -Force -ErrorAction SilentlyContinue)) {
                        if ($ch.Name -eq 'refenv') { continue }
                        $target = Join-Path $dst $ch.Name
                        if ($ch.PSIsContainer) { Copy-Item -LiteralPath $ch.FullName -Destination $target -Recurse -Force }
                        else { Copy-Item -LiteralPath $ch.FullName -Destination $target -Force }
                    }
                } elseif (Test-Path -LiteralPath $cur) {
                    Copy-Item -LiteralPath $cur -Destination $dst -Recurse -Force
                }
            } elseif (Test-Path -LiteralPath $cur) {
                Copy-Item -LiteralPath $cur -Destination $dst -Force
            }
        }
        $mm = Join-Path $ProgramRoot 'models\manifest.json'
        if (Test-Path -LiteralPath $mm) {
            $dstDir = Join-Path $backupDir 'models'
            New-Item -ItemType Directory -Force -Path $dstDir | Out-Null
            Copy-Item -LiteralPath $mm -Destination (Join-Path $dstDir 'manifest.json') -Force
        }
    } else {
        if (Test-Path -LiteralPath $backupDir) { Copy-TreeContents $backupDir $ProgramRoot }
    }
}

function Invoke-RotoistUpdate {
    $ProgramRoot = Get-UpdateInstallRoot
    $checkOnly = [bool]$script:opts.Check
    $cacheDir = Join-Path $ProgramRoot 'cache\setup'
    $markersDir = Join-Path $cacheDir 'markers'
    $srcMarkers = @('nuke\rotoist_simple.py', 'engine\rotoist_analysis.py', 'scripts\install_rotoist.ps1', 'tools\fetch_models.py')
    $missing = @($srcMarkers | Where-Object { -not (Test-Path -LiteralPath (Join-Path $ProgramRoot $_)) })
    if ($missing.Count -gt 0) {
        throw "Rotoist installation not found at $ProgramRoot (missing $($missing[0])). Pass -Dir <folder> or run install.cmd first."
    }
    if (Test-Path -LiteralPath (Join-Path $ProgramRoot '.git')) {
        throw "This is a git checkout ($ProgramRoot). Use git pull and build scripts there instead of the binary updater."
    }

    $haveCommit = Read-UpdateMarker (Join-Path $markersDir 'repo.commit')
    $haveBundleSha = Read-UpdateMarker (Join-Path $markersDir 'bundle.sha256')
    $haveModelsSha = Read-UpdateMarker (Join-Path $markersDir 'models.sha256')

    $latestCommit = ''
    $tag = ''
    $repoZipUrl = ''
    $repoZipLocal = ''
    $checksums = @{}
    $assetLocal = @{}
    $assetUrl = @{}
    $sourceDl = Join-Path $cacheDir 'updates\Rotoist-source.zip'
    $sourceDlReady = $false

    $headers = @{ 'User-Agent' = 'Rotoist-Updater'; 'Accept' = 'application/vnd.github+json' }
    $tmpCs = Join-Path $cacheDir 'updates\checksums.update.txt'
    $updDir = Join-Path $cacheDir 'updates'
    if (-not (Test-Path -LiteralPath $updDir)) { New-Item -ItemType Directory -Force -Path $updDir | Out-Null }

    if ($script:opts.ReleaseDir) {
        $relDir = (Resolve-Path -LiteralPath $script:opts.ReleaseDir).Path.TrimEnd('\')
        $checksums = Read-UpdateChecksums (Join-Path $relDir 'checksums.txt')
        $tag = 'local'
        foreach ($k in @($checksums.Keys)) { $assetLocal[$k] = Join-Path $relDir $k }
    } elseif ($script:opts.ReleaseBase) {
        $base = $script:opts.ReleaseBase.TrimEnd('/')
        Invoke-Download "$base/checksums.txt" $tmpCs 'update checksums.txt'
        $checksums = Read-UpdateChecksums $tmpCs
        $tag = 'custom'
        foreach ($k in @($checksums.Keys)) { $assetUrl[$k] = "$base/$k" }
    } else {
        Write-Info "checking GitHub ($($script:RepoSlug), branch $($script:Branch)) ..."
        $ci = Invoke-RestMethod -Uri "https://api.github.com/repos/$($script:RepoSlug)/commits/$($script:Branch)" -Headers $headers -TimeoutSec 60
        $latestCommit = [string]$ci.sha
        $ri = Invoke-RestMethod -Uri "https://api.github.com/repos/$($script:RepoSlug)/releases/latest" -Headers $headers -TimeoutSec 60
        $tag = [string]$ri.tag_name
        $csAsset = @($ri.assets | Where-Object { $_.name -eq 'checksums.txt' }) | Select-Object -First 1
        if (-not $csAsset) { throw "latest GitHub release ($tag) has no checksums.txt asset" }
        Invoke-Download ([string]$csAsset.browser_download_url) $tmpCs 'update checksums.txt'
        $checksums = Read-UpdateChecksums $tmpCs
        foreach ($a in @($ri.assets)) { if ($a.name -and $a.browser_download_url) { $assetUrl[[string]$a.name] = [string]$a.browser_download_url } }
        if ($script:opts.RepoUrl) { $repoZipUrl = $script:opts.RepoUrl }
        else { $repoZipUrl = "https://github.com/$($script:RepoSlug)/archive/refs/heads/$($script:Branch).zip" }
    }

    if ($script:opts.RepoZip) {
        $src = $script:opts.RepoZip
        if ($src -match '^https?://') {
            if (-not $repoZipUrl) { $repoZipUrl = $src }
            else { $repoZipUrl = $src }
        } else {
            if (-not (Test-Path -LiteralPath $src)) { throw "-RepoZip not found: $src" }
            $repoZipLocal = (Resolve-Path -LiteralPath $src).Path
            $latestCommit = Get-Sha256 $repoZipLocal
        }
    }
    if (-not $latestCommit) {
        if ($repoZipLocal) { $latestCommit = Get-Sha256 $repoZipLocal }
        elseif ($repoZipUrl) {
            Invoke-Download $repoZipUrl $sourceDl 'Rotoist source archive'
            $sourceDlReady = $true
            $latestCommit = Get-Sha256 $sourceDl
        } else { throw "cannot determine latest source revision" }
    }

    $bundleName = ''
    foreach ($n in @($checksums.Keys)) { if ($n -like '*-ofx-bundle.zip') { $bundleName = $n; break } }
    $modelsName = ''
    foreach ($n in @($checksums.Keys)) { if ($n -like '*-models-exported.zip') { $modelsName = $n; break } }
    if (-not $bundleName) { throw "release checksums.txt has no *-ofx-bundle.zip entry" }
    $bundleSha = [string]$checksums[$bundleName]
    $modelsSha = if ($modelsName -and $checksums.ContainsKey($modelsName)) { [string]$checksums[$modelsName] } else { '' }

    $markersOk = $true
    foreach ($rel in @('nuke\rotoist_simple.py', 'scripts\install_rotoist.ps1', 'models\manifest.json', 'tools\fetch_models.py')) {
        if (-not (Test-Path -LiteralPath (Join-Path $ProgramRoot $rel))) { $markersOk = $false }
    }
    $srcChanged = ($haveCommit -ne $latestCommit) -or (-not $markersOk)
    $bundleChanged = ($haveBundleSha -ne $bundleSha)
    $modelsInstalled = (Test-Path -LiteralPath (Join-Path $ProgramRoot 'models\manifest.json')) -and (
        (Test-Path -LiteralPath (Join-Path $ProgramRoot 'models\vitmatte')) -or (Test-Path -LiteralPath (Join-Path $ProgramRoot 'models\sam31')))

    $short = { param($x) if ($x -and $x.Length -gt 12) { $x.Substring(0, 12) } else { $x } }
    Write-Host ""
    Write-Host "  Rotoist Update" -ForegroundColor White
    Write-Info "install folder : $ProgramRoot"
    Write-Info "installed      : commit $(if ($haveCommit) { & $short $haveCommit } else { '(unknown)' }), bundle $(if ($haveBundleSha) { & $short $haveBundleSha } else { '(unknown)' })"
    Write-Info "latest         : commit $(& $short $latestCommit), release $tag, bundle $(& $short $bundleSha)"
    if (-not $srcChanged -and -not $bundleChanged) {
        Write-Ok "Rotoist is up to date."
        return 0
    }
    Write-Host "[Rotoist] Updates available:" -ForegroundColor Yellow
    if ($srcChanged) { Write-Host "  - source/scripts/docs (commit $(& $short $latestCommit))" }
    $bundleAsset = if ($assetLocal.ContainsKey($bundleName)) { $assetLocal[$bundleName] } else { $null }
    $bundleSize = $null
    if ($bundleAsset -and (Test-Path -LiteralPath $bundleAsset)) { $bundleSize = (Get-Item -LiteralPath $bundleAsset).Length }
    Write-Host "  - engine bundle $bundleName$(if ($bundleSize) { ' (' + (Format-Size $bundleSize) + ')' } else { '' })"
    Write-Info "models         : $(if ($modelsInstalled) { 'installed - updated only if the manifest changed' } else { 'not installed (skipped)' })"
    if ($checkOnly) { return 0 }

    if (-not $script:opts.Yes) {
        if ([Console]::IsInputRedirected) { throw "Update confirmation required in a non-interactive session: re-run with -Yes." }
        $ans = Read-Host "Update now? [Y/n]"
        if ($ans -and -not ([string]$ans).Trim().ToLowerInvariant().StartsWith('y')) { Write-Info "update cancelled"; return 0 }
    }
    $nukes = @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -match '^Nuke' })
    if ($nukes.Count -gt 0) { throw "Close Nuke 17.1 before updating ($($nukes[0].ProcessName) is running)." }

    $stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
    $backupDir = Join-Path $cacheDir "updates\backup_$stamp"
    $stageDir = Join-Path $cacheDir "updates\stage_$stamp"
    $transcript = $false
    try { Start-Transcript -LiteralPath (Join-Path $cacheDir 'update.log') -Append | Out-Null; $transcript = $true } catch { }
    $oldManifestSha = ''
    $oldModelsManifest = Join-Path $ProgramRoot 'models\manifest.json'
    if (Test-Path -LiteralPath $oldModelsManifest) { $oldManifestSha = Get-Sha256 $oldModelsManifest }
    $srcExtract = $null
    $addedSourceFiles = New-Object System.Collections.Generic.List[string]
    $bundleBackup = ''
    $liveBundle = Join-Path $ProgramRoot 'dist\ofx\Rotoist.ofx.bundle'
    $success = $false
    $newManifestSha = $oldManifestSha
    try {
        Write-Step "Updating Rotoist ($tag)"
        if ($srcChanged) {
            Write-Step "1/4 Source files"
            if ($repoZipLocal) { $srcZipPath = $repoZipLocal }
            elseif ($sourceDlReady) { $srcZipPath = $sourceDl }
            elseif ($repoZipUrl) {
                Invoke-Download $repoZipUrl $sourceDl 'Rotoist source archive'
                $srcZipPath = $sourceDl
            } else { throw "no source archive available" }
            $srcExtract = Join-Path $stageDir 'src'
            if (Test-Path -LiteralPath $srcExtract) { Remove-Item -LiteralPath $srcExtract -Recurse -Force }
            Expand-Zip $srcZipPath $srcExtract 'Rotoist source archive'
            $top = @(Get-ChildItem -LiteralPath $srcExtract -Directory -ErrorAction SilentlyContinue) | Select-Object -First 1
            if (-not $top) { throw "source archive has no top-level folder" }
            foreach ($rel in $srcMarkers) {
                if (-not (Test-Path -LiteralPath (Join-Path $top.FullName $rel))) { throw "source archive is incomplete (missing $rel)" }
            }
            Copy-UpdateBackup $ProgramRoot $top.FullName $backupDir 'backup'
            foreach ($nf in @(Get-ChildItem -LiteralPath $top.FullName -Recurse -File -Force)) {
                $rel = $nf.FullName.Substring($top.FullName.Length).TrimStart('\')
                $targetFile = Join-Path $ProgramRoot $rel
                if (-not (Test-Path -LiteralPath $targetFile)) { $addedSourceFiles.Add($targetFile) }
            }
            Copy-TreeContents $top.FullName $ProgramRoot
            Write-Ok "source files updated"
            $newModelsManifest = Join-Path $ProgramRoot 'models\manifest.json'
            if (Test-Path -LiteralPath $newModelsManifest) { $newManifestSha = Get-Sha256 $newModelsManifest }
            # python requirements: only touch pip when requirements-runtime.txt changed
            $refpy = Join-Path $ProgramRoot 'tools\refenv\Scripts\python.exe'
            $req = Join-Path $ProgramRoot 'tools\requirements-runtime.txt'
            if ((Test-Path -LiteralPath $refpy) -and (Test-Path -LiteralPath $req)) {
                $reqMarker = Join-Path $ProgramRoot 'tools\refenv\.rotoist-runtime.sha256'
                $wantReq = Get-Sha256 $req
                $haveReq = Read-UpdateMarker $reqMarker
                if ($wantReq -ne $haveReq) {
                    Write-Info "installing updated helper packages ..."
                    $rc = Invoke-NativeLive $refpy @('-m', 'pip', 'install', '--disable-pip-version-check', '-r', $req)
                    if ($rc -ne 0) { throw "pip install failed for updated requirements (exit $rc)" }
                    Set-Content -LiteralPath $reqMarker -Value $wantReq -Encoding ASCII
                }
            }
        }

        if ($bundleChanged) {
            Write-Step "2/4 Engine bundle"
            $localB = if ($assetLocal.ContainsKey($bundleName)) { $assetLocal[$bundleName] } else { '' }
            $urlB = if ($assetUrl.ContainsKey($bundleName)) { $assetUrl[$bundleName] } else { '' }
            $bundleZip = Save-UpdateAsset $bundleName $localB $urlB $bundleSha $cacheDir
            $bundleStage = Join-Path $stageDir 'bundle'
            if (Test-Path -LiteralPath $bundleStage) { Remove-Item -LiteralPath $bundleStage -Recurse -Force }
            Expand-Zip $bundleZip $bundleStage "engine bundle ($bundleName)"
            $stageBundle = Join-Path $bundleStage 'dist\ofx\Rotoist.ofx.bundle'
            if (-not (Test-Path -LiteralPath (Join-Path $stageBundle 'Contents\Win64\Rotoist.ofx'))) { throw "engine bundle archive is invalid (Rotoist.ofx missing)" }
            if (-not (Test-Path -LiteralPath (Join-Path $stageBundle 'Contents\Win64\rotoist_cli.exe'))) { throw "engine bundle archive is invalid (rotoist_cli.exe missing)" }
            New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
            if (Test-Path -LiteralPath $liveBundle) {
                $bundleBackup = Join-Path $backupDir 'Rotoist.ofx.bundle'
                if (Test-Path -LiteralPath $bundleBackup) { Remove-Item -LiteralPath $bundleBackup -Recurse -Force }
                Move-Item -LiteralPath $liveBundle -Destination $bundleBackup
            }
            $destOfx = Split-Path -Path $liveBundle -Parent
            if (-not (Test-Path -LiteralPath $destOfx)) { New-Item -ItemType Directory -Force -Path $destOfx | Out-Null }
            Move-Item -LiteralPath $stageBundle -Destination $liveBundle
            Write-Ok "engine bundle updated ($bundleName)"
        }

        if ($modelsInstalled) {
            Write-Step "3/4 Models"
            $recordsOk = Test-ModelRecords $ProgramRoot @('vitmatte', 'birefnet', 'classifier')
            $modelsChanged = $false
            if ($srcChanged -and ($oldManifestSha -ne $newManifestSha)) { $modelsChanged = $true }
            if (-not $recordsOk) { $modelsChanged = $true }
            if ($haveModelsSha -and $modelsSha -and ($haveModelsSha -ne $modelsSha)) { $modelsChanged = $true }
            if ($modelsChanged) {
                if ($modelsName -and $modelsSha) {
                    $localM = if ($assetLocal.ContainsKey($modelsName)) { $assetLocal[$modelsName] } else { '' }
                    $urlM = if ($assetUrl.ContainsKey($modelsName)) { $assetUrl[$modelsName] } else { '' }
                    $modelsZip = Save-UpdateAsset $modelsName $localM $urlM $modelsSha $cacheDir
                    Expand-Zip $modelsZip $ProgramRoot "exported models ($modelsName)"
                    if (-not (Test-ModelRecords $ProgramRoot @('vitmatte', 'birefnet', 'classifier'))) { throw "exported models extraction failed (records missing/wrong size)" }
                } elseif (-not $recordsOk) {
                    throw "exported model files are missing and the release has no models archive"
                }
                $refpy = Join-Path $ProgramRoot 'tools\refenv\Scripts\python.exe'
                if (Test-Path -LiteralPath $refpy) {
                    if (-not (Test-SamSetReady $refpy $ProgramRoot 'sam31')) {
                        Write-Info "fetching SAM 3.1 ONNX models ..."
                        Invoke-FetchModels $refpy $ProgramRoot @('--download', '--files', 'all', '--set', 'sam31')
                    }
                }
                Copy-ModelLicenses $ProgramRoot
                Write-Ok "models updated"
            } else {
                Write-Ok "models already up to date"
                Copy-ModelLicenses $ProgramRoot
            }
        } else {
            Write-Info "models not installed - skipped"
        }

        Write-Step "4/4 Nuke loader + doctor"
        Invoke-InstallRotoist $ProgramRoot $script:opts.OfxMode $script:opts.NukeUserDir '' $false
        $nukeDir = Find-NukeDir $script:opts.NukeDir
        if ($modelsInstalled -and $nukeDir) {
            $cliOk = Test-RotoistCli $ProgramRoot $nukeDir
            if (-not $cliOk) { throw "rotoist_cli doctor failed after update" }
            Write-Ok "rotoist_cli doctor PASS"
        } elseif (-not $modelsInstalled) {
            Write-Warn "models are not installed - skipped strict CLI doctor"
        }

        Write-UpdateMarker (Join-Path $markersDir 'repo.commit') $latestCommit
        Write-UpdateMarker (Join-Path $markersDir 'bundle.sha256') $bundleSha
        if ($modelsInstalled -and $modelsSha) { Write-UpdateMarker (Join-Path $markersDir 'models.sha256') $modelsSha }
        if ($tag -and $tag -notin @('local', 'custom')) {
            Write-UpdateMarker (Join-Path $markersDir 'bundle.version') ($tag -replace '^v', '')
        }
        $success = $true
        Write-Host ""
        Write-Host "[Rotoist] ============================================================" -ForegroundColor Green
        Write-Host "[Rotoist]  Rotoist updated ($tag / commit $(& $short $latestCommit))" -ForegroundColor Green
        Write-Host "[Rotoist] ============================================================" -ForegroundColor Green
        Write-Info "install folder : $ProgramRoot"
        Write-Info "restart Nuke 17.1 to load the updated loader and engine bundle."
        Write-Info "update log     : $(Join-Path $cacheDir 'update.log')"
        return 0
    } catch {
        Write-Err $_.Exception.Message
        if ($_.ScriptStackTrace) { Write-Host ("[Rotoist]   at " + ($_.ScriptStackTrace -split "`n" | Select-Object -First 1)) -ForegroundColor DarkGray }
        Write-Warn "rolling back update ..."
        try {
            if ($srcChanged -and (Test-Path -LiteralPath $backupDir)) { Copy-UpdateBackup $ProgramRoot '' $backupDir 'restore' }
            foreach ($af in @($addedSourceFiles)) {
                if ($af -and (Test-Path -LiteralPath $af)) { Remove-Item -LiteralPath $af -Force -ErrorAction SilentlyContinue }
            }
            if ($bundleChanged -and $bundleBackup -and (Test-Path -LiteralPath $bundleBackup)) {
                if (Test-Path -LiteralPath $liveBundle) { Remove-Item -LiteralPath $liveBundle -Recurse -Force -ErrorAction SilentlyContinue }
                Move-Item -LiteralPath $bundleBackup -Destination $liveBundle -ErrorAction SilentlyContinue
            }
        } catch { Write-Warn "rollback incomplete: $($_.Exception.Message)" }
        return 1
    } finally {
        if ($success) {
            if (Test-Path -LiteralPath $backupDir) { Remove-Item -LiteralPath $backupDir -Recurse -Force -ErrorAction SilentlyContinue }
        }
        if (Test-Path -LiteralPath $stageDir) { Remove-Item -LiteralPath $stageDir -Recurse -Force -ErrorAction SilentlyContinue }
        if ($transcript) { try { Stop-Transcript | Out-Null } catch { } }
    }
}

# =====================================================================================================
# main
# =====================================================================================================
$script:rawArgs = @($args)
$script:transcriptOn = $false
$exitCode = 0
$ProgramRoot = ''
try {
    Parse-Args
    if ($script:opts.Help) { Show-Usage; exit 0 }
    if ($script:opts.Update -or $script:opts.Check) {
        $updateRc = Invoke-RotoistUpdate
        if (-not $script:opts.NoPause -and -not $script:opts.Check) { Wait-BeforeExit }
        exit $updateRc
    }
    if ($script:opts.Full) { $script:opts.WithSam3Text = $true }
    if ($script:opts.OfxMode) {
        if ($script:opts.OfxMode.ToLowerInvariant() -eq 'userenv') { $script:opts.OfxMode = 'UserEnv' }
        elseif ($script:opts.OfxMode.ToLowerInvariant() -eq 'commonfiles') { $script:opts.OfxMode = 'CommonFiles' }
        else { throw "Invalid -OfxMode '$($script:opts.OfxMode)' (use UserEnv or CommonFiles)" }
    }

    $scriptDir = $PSScriptRoot
    $repoRoot = Split-Path -Path $scriptDir -Parent
    $inRepo = (Test-Path -LiteralPath (Join-Path $repoRoot 'nuke\rotoist_simple.py')) -and (Test-Path -LiteralPath (Join-Path $repoRoot 'scripts\install_rotoist.ps1'))
    $explicitTarget = if ($script:opts.ProgramRoot) { $script:opts.ProgramRoot } elseif ($script:opts.Dir) { $script:opts.Dir } elseif ($env:ROTOIST_DIR) { $env:ROTOIST_DIR } else { '' }
    if ($explicitTarget) { $ProgramRoot = $explicitTarget }
    elseif ($inRepo) { $ProgramRoot = $repoRoot }
    else { $ProgramRoot = Join-Path $env:LOCALAPPDATA 'Rotoist' }
    if (-not [IO.Path]::IsPathRooted($ProgramRoot)) { $ProgramRoot = Join-Path (Get-Location).Path $ProgramRoot }
    $ProgramRoot = [IO.Path]::GetFullPath($ProgramRoot).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $ProgramRoot)) { New-Item -ItemType Directory -Force -Path $ProgramRoot | Out-Null }
    $cacheDir = Join-Path $ProgramRoot 'cache\setup'
    $markersDir = Join-Path $cacheDir 'markers'
    New-Item -ItemType Directory -Force -Path $cacheDir, $markersDir | Out-Null
    $logPath = Join-Path $ProgramRoot 'install.log'
    try { Start-Transcript -LiteralPath $logPath -Append | Out-Null; $script:transcriptOn = $true } catch { }

    Write-Host ""
    Write-Host "  Rotoist $($script:Version) installer" -ForegroundColor White
    Write-Info "install folder: $ProgramRoot"
    Write-Info "log file      : $logPath"
    Write-Info "mode          : $(if ($inRepo -and ($ProgramRoot -eq $repoRoot.TrimEnd('\'))) { 'in-repo checkout' } else { 'standalone download' })$(if ($script:opts.WithSam3Text) { ' + full (legacy sam3 text set)' })$(if ($script:opts.NoModels) { ' + no models' })"

    Write-Step "1/8 Checking Nuke 17.1, GPU, disk space and Python 3.12"
    $nukeDir = Find-NukeDir $script:opts.NukeDir
    if (-not $nukeDir) {
        throw "Foundry Nuke 17.1 was not found (looked for C:\Program Files\Nuke17.1v2\Nuke17.1.exe). Install Nuke 17.1 first, then re-run install.cmd (or pass -NukeDir <folder>)."
    }
    Write-Ok "Nuke 17.1: $nukeDir"
    $gpu = @(Get-CimInstance Win32_VideoController -ErrorAction SilentlyContinue | Where-Object { $_.Name -match 'NVIDIA' })
    if ($gpu.Count -gt 0) { Write-Ok "NVIDIA GPU: $($gpu[0].Name)" }
    else { Write-Warn "no NVIDIA GPU detected - Rotoist works on CPU very slowly; CorridorKey needs an NVIDIA GPU (CUDA 12)" }
    try {
        $driveName = $ProgramRoot.Substring(0, 1)
        $freeGB = [math]::Round((Get-PSDrive -Name $driveName).Free / 1GB, 1)
        if ($freeGB -lt 8) { Write-Warn "only $freeGB GB free on ${driveName}: - a full install needs ~15 GB (engine + models + CorridorKey)" }
        else { Write-Ok "free disk space on ${driveName}: $freeGB GB" }
    } catch { }
    $py312 = Ensure-Python312 $script:opts.PythonExe
    Write-Ok "Python 3.12: $py312"

    Ensure-RepoFiles $ProgramRoot $cacheDir | Out-Null
    if (-not ($inRepo -and ($ProgramRoot -eq $repoRoot.TrimEnd('\')))) {
        $scriptDir = Join-Path $ProgramRoot 'scripts'
    }

    Write-Step "3/8 Confirming licences"
    Confirm-ModelLicenses $script:opts.WithSam3Text

    # Decide CorridorKey path/state before long downloads so the prompt happens up front.
    $ckExternal = ''
    $ckTarget = ''
    $ckInstall = $false
    $ckManual = $false
    if ($script:opts.CKBackend) {
        $given = $script:opts.CKBackend
        if (Test-CkComplete $given) { $ckExternal = (Resolve-Path -LiteralPath $given).Path.TrimEnd('\') }
        elseif ((Test-Path -LiteralPath $given) -and -not (Test-CkBackendCode $given) -and (@(Get-ChildItem -LiteralPath $given -Force -ErrorAction SilentlyContinue).Count -gt 0)) {
            throw "-CKBackend is not a CorridorKey 2.0 backend (corridorkey\runtime.py missing): $given"
        } else {
            $ckTarget = $given
            $ckManual = $true
        }
    } else {
        $ckExternal = Find-ExistingCk $ProgramRoot $script:opts.NukeUserDir
        $ckTarget = Join-Path $ProgramRoot 'third_party\CorridorKey2.0'
    }
    if (-not $ckExternal) {
        $ckManagedComplete = (-not $ckManual) -and (Test-CkComplete $ckTarget)
        if ($ckManagedComplete) {
            $ckExternal = (Resolve-Path -LiteralPath $ckTarget).Path.TrimEnd('\')
            Write-Ok "CorridorKey 2.0 already installed: $ckExternal (used read-only)"
        } elseif ($script:opts.SkipCorridorKey) {
            Write-Warn "CorridorKey 2.0 skipped (-SkipCorridorKey): object modes work; CorridorKey keying/refinement needs it"
        } else {
            $ckInstall = Confirm-CorridorKeyInstall $ckTarget
            if (-not $ckInstall) { Write-Warn "CorridorKey 2.0 skipped: Rotoist object modes work without it; install later with install.cmd -AcceptCorridorKeyLicense" }
        }
    } else {
        Write-Ok "CorridorKey 2.0 found: $ckExternal (used read-only; its licence continues to apply)"
    }

    Write-Step "4/8 Rotoist engine bundle (OFX plugin + DLLs + rotoist_cli.exe)"
    $bundleDir = Join-Path $ProgramRoot 'dist\ofx\Rotoist.ofx.bundle'
    $bundleExe = Join-Path $bundleDir 'Contents\Win64\Rotoist.ofx'
    $bundleMarker = Join-Path $markersDir 'bundle.version'
    $bundleShaMarker = Join-Path $markersDir 'bundle.sha256'
    $bundleHave = if (Test-Path -LiteralPath $bundleMarker) { (Get-Content -LiteralPath $bundleMarker -Raw -ErrorAction SilentlyContinue).Trim() } else { '' }
    $bundleHaveSha = if (Test-Path -LiteralPath $bundleShaMarker) { (Get-Content -LiteralPath $bundleShaMarker -Raw -ErrorAction SilentlyContinue).Trim() } else { '' }
    $bundleWantSha = ''
    $checksums = $null
    try {
        $checksums = Get-Checksums $cacheDir
        if ($checksums.ContainsKey($script:AssetOfx)) { $bundleWantSha = [string]$checksums[$script:AssetOfx] }
    } catch {
        if (-not (Test-Path -LiteralPath $bundleExe)) { throw }
    }
    $bundleUpToDate = $false
    if (Test-Path -LiteralPath $bundleExe) {
        if ($bundleWantSha -and $bundleHaveSha -and ($bundleHaveSha -eq $bundleWantSha)) { $bundleUpToDate = $true }
        elseif ((-not $bundleWantSha) -and ($bundleHave -eq $script:Version)) { $bundleUpToDate = $true }
    }
    if ($bundleUpToDate) {
        Write-Ok "engine bundle $($script:Version) already installed"
    } else {
        if (-not $checksums) { $checksums = Get-Checksums $cacheDir }
        $ofxZip = Get-ReleaseAsset $script:AssetOfx $checksums $cacheDir
        Expand-Zip $ofxZip $ProgramRoot "engine bundle ($($script:AssetOfx))"
        if (-not (Test-Path -LiteralPath $bundleExe)) { throw "engine bundle extraction failed: $bundleExe missing" }
        $cliInBundle = Join-Path $bundleDir 'Contents\Win64\rotoist_cli.exe'
        if (-not (Test-Path -LiteralPath $cliInBundle)) { Write-Warn "rotoist_cli.exe not present in the bundle (keying range scan may fall back to the build folder)" }
        Set-Content -LiteralPath $bundleMarker -Value $script:Version -Encoding ASCII
        $newSha = if ($bundleWantSha) { $bundleWantSha } else { Get-Sha256 $ofxZip }
        Set-Content -LiteralPath $bundleShaMarker -Value $newSha -Encoding ASCII
        Write-Ok "engine bundle $($script:Version) installed: $bundleDir"
    }

    $refpy = Ensure-HelperEnv $ProgramRoot $py312

    Write-Step "6/8 Models (exported ONNX package + hosted SAM 3.1$(if ($script:opts.WithSam3Text) { ' + optional SAM 3 text set' }))"
    if ($script:opts.NoModels) {
        Write-Warn "model installation skipped (-NoModels): Rotoist will not be usable until models are installed"
    } else {
        Copy-ModelLicenses $ProgramRoot
        if (Test-ModelRecords $ProgramRoot @('vitmatte', 'birefnet', 'classifier')) {
            Write-Ok "exported models (ViTMatte, BiRefNet, classifier) already installed"
        } else {
            if (-not (Get-Variable -Name checksums -Scope Script -ErrorAction SilentlyContinue)) { $checksums = Get-Checksums $cacheDir }
            $modelsZip = Get-ReleaseAsset $script:AssetModels $checksums $cacheDir
            Expand-Zip $modelsZip $ProgramRoot "exported models ($($script:AssetModels))"
            if (-not (Test-ModelRecords $ProgramRoot @('vitmatte', 'birefnet', 'classifier'))) { throw "exported models extraction failed: expected files missing or wrong size under $ProgramRoot\models" }
            Write-Ok "exported models installed (ViTMatte S/B, BiRefNet guide, classifier)"
        }
        # Hosted SAM 3.1
        if (Test-SamSetReady $refpy $ProgramRoot 'sam31') {
            Write-Ok "SAM 3.1 already present (models\sam31)"
        } else {
            Write-Info "fetching SAM 3.1 ONNX models from Hugging Face (promc/sam3.1-onnx, ~0.85 GB, SHA-256 verified) ..."
            Invoke-FetchModels $refpy $ProgramRoot @('--download', '--files', 'all', '--set', 'sam31')
        }
        $verifySets = @('--set', 'sam31', '--set', 'vitmatte', '--set', 'birefnet', '--set', 'classifier')
        if ($script:opts.WithSam3Text) {
            if (Test-SamSetReady $refpy $ProgramRoot 'sam3') {
                Write-Ok "optional SAM 3 text-prompt set already present (models\sam3)"
            } else {
                Write-Info "fetching optional legacy SAM 3 text-prompt set from Hugging Face (wkentaro/sam3-onnx-models-v0.7.0, ~1.7 GB) ..."
                Invoke-FetchModels $refpy $ProgramRoot @('--download', '--files', 'all', '--set', 'sam3')
            }
            $verifySets += @('--set', 'sam3')
        }
        if ($script:opts.Verify) {
            Write-Info "verifying model SHA-256 checksums ..."
            Invoke-FetchModels $refpy $ProgramRoot (@('--verify', '--files', 'all') + $verifySets)
        } else {
            $vr = Invoke-NativeCapture $refpy (@((Join-Path $ProgramRoot 'tools\fetch_models.py'), '--verify', '--files', 'all', '--quick') + $verifySets)
            foreach ($line in $vr.Output) { Write-Host "[Rotoist]   $line" }
            if ($vr.ExitCode -ne 0) { throw "model verification failed (re-run install.cmd or use -Verify for full SHA-256 check)" }
        }
        Copy-ModelLicenses $ProgramRoot
    }

    if ($ckInstall) {
        Write-Step "6b/8 CorridorKey 2.0 (from upstream; NOT redistributed with Rotoist)"
        $ckPyPath = Install-CorridorKeyBackend $ckTarget $py312 $cacheDir
        $ckExternal = (Resolve-Path -LiteralPath $ckTarget).Path.TrimEnd('\')
        Write-Ok "CorridorKey 2.0 installed: $ckExternal (python: $ckPyPath)"
    }

    Invoke-InstallRotoist $ProgramRoot $script:opts.OfxMode $script:opts.NukeUserDir $ckExternal $script:opts.WithSam3Text

    Write-Step "8/8 CLI doctor and final summary"
    if ($script:opts.NoModels) {
        Write-Warn "skipping strict CLI doctor because -NoModels was used"
    } else {
        $cliOk = Test-RotoistCli $ProgramRoot $nukeDir
        if (-not $cliOk) { throw "rotoist_cli doctor failed - see output above (models or runtime missing?)" }
        Write-Ok "rotoist_cli doctor PASS"
    }

    Write-Host ""
    Write-Host "[Rotoist] ============================================================" -ForegroundColor Green
    Write-Host "[Rotoist]  Rotoist $($script:Version) is ready in Nuke 17.1!" -ForegroundColor Green
    Write-Host "[Rotoist] ============================================================" -ForegroundColor Green
    Write-Info "install folder : $ProgramRoot"
    Write-Info "engine bundle  : $bundleDir"
    $sam3Present = (-not $script:opts.NoModels) -and (Test-Path -LiteralPath (Join-Path $ProgramRoot 'models\sam3\bpe_simple_vocab_16e6.txt'))
    $modelsNote = if ($script:opts.NoModels) { 'skipped (-NoModels)' }
                  elseif ($sam3Present) { 'runtime sets + optional legacy SAM 3 text set' }
                  else { 'runtime sets (SAM 3.1, ViTMatte, BiRefNet, classifier); optional legacy sam3 text set not installed - use /Full to add it' }
    Write-Info "models         : $(Join-Path $ProgramRoot 'models') ($modelsNote)"
    Write-Info "helper env     : $(Join-Path $ProgramRoot 'tools\refenv')"
    Write-Info "CorridorKey    : $(if ($ckExternal) { $ckExternal } else { 'not installed (optional - object modes still work)' })"
    Write-Info "Nuke loader    : $(Join-Path ($(if ($script:opts.NukeUserDir) { $script:opts.NukeUserDir } else { Join-Path $env:USERPROFILE '.nuke' })) 'Rotoist')"
    Write-Info "log file       : $logPath"
    Write-Host ""
    Write-Host "[Rotoist] Next step: restart Nuke 17.1 -> Nodes > Rotoist > Rotoist" -ForegroundColor Cyan
    Write-Host "[Rotoist] Model licences / notices: $ProgramRoot\THIRD_PARTY_NOTICES.md and $ProgramRoot\models\Licenses\" -ForegroundColor Cyan
    if (-not $ckExternal) {
        Write-Host "[Rotoist] CorridorKey keying/refinement needs the optional backend: re-run install.cmd with -AcceptCorridorKeyLicense to add it." -ForegroundColor Cyan
    }
    Write-Host ""
} catch {
    Write-Err $_.Exception.Message
    if ($_.ScriptStackTrace) { Write-Host ("[Rotoist]   at " + ($_.ScriptStackTrace -split "`n" | Select-Object -First 1)) -ForegroundColor DarkGray }
    Write-Host "[Rotoist] Installation did not complete. See log: $(if ($ProgramRoot) { Join-Path $ProgramRoot 'install.log' } else { '(not created)' })" -ForegroundColor Red
    $exitCode = 1
} finally {
    if ($script:transcriptOn) { try { Stop-Transcript | Out-Null } catch { } }
    Wait-BeforeExit
}
exit $exitCode
