# Rotoist build helper (Windows / VS 2022 Build Tools).
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1 -Doctor
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1 -Targets Rotoist
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1 -Clean
# Assumes third_party\vcpkg_installed\x64-windows (OpenImageIO 3.2.1.2) and third_party\onnxruntime are present.
param(
    [string]$ProgramRoot = '',
    [ValidateSet('Release', 'Debug', 'RelWithDebInfo')]
    [string]$Configuration = 'Release',
    [string[]]$Targets = @('Rotoist', 'rotoist_cli'),
    [switch]$Clean,
    [switch]$SkipConfigure,
    [switch]$Doctor,
    [switch]$DoctorOnly
)
$ErrorActionPreference = 'Stop'
if (-not $ProgramRoot) { $ProgramRoot = Split-Path $PSScriptRoot -Parent }
$ProgramRoot = (Resolve-Path -LiteralPath $ProgramRoot).Path.TrimEnd('\')
$buildDir = Join-Path $ProgramRoot 'build\core'
$env:PYTHONIOENCODING = 'utf-8'

function Find-CMake {
    $cmd = Get-Command cmake.exe -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { return $cmd.Source }
    $cands = @(
        'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe',
        'C:\Program Files\Microsoft Visual Studio\2022\Community\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe',
        'C:\Program Files\Microsoft Visual Studio\2022\Professional\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
    )
    foreach ($c in $cands) { if (Test-Path -LiteralPath $c) { return $c } }
    throw 'cmake.exe not found (install VS 2022 Build Tools with the C++ CMake tools component)'
}
$cmake = Find-CMake

if (-not $DoctorOnly) {
    if ($Clean -and (Test-Path -LiteralPath $buildDir)) {
        Write-Host "[build] removing $buildDir"
        Remove-Item -LiteralPath $buildDir -Recurse -Force
    }
    if (-not $SkipConfigure -or -not (Test-Path -LiteralPath (Join-Path $buildDir 'CMakeCache.txt'))) {
        Write-Host "[build] configure (preset vs2022-x64)"
        Push-Location $ProgramRoot
        try { & $cmake --preset vs2022-x64 } finally { Pop-Location }
        if ($LASTEXITCODE -ne 0) { throw "cmake configure failed (exit $LASTEXITCODE)" }
    }
    Write-Host "[build] build ${Configuration}: $($Targets -join ', ')"
    & $cmake --build $buildDir --config $Configuration --target @Targets
    if ($LASTEXITCODE -ne 0) { throw "cmake build failed (exit $LASTEXITCODE)" }
}

if ($Doctor -or $DoctorOnly) {
    Write-Host '[build] doctor'
    $cl = Join-Path $buildDir "bin\$Configuration\rotoist_cli.exe"
    $nukeDir = 'C:\Program Files\Nuke17.1v2'
    if (Test-Path -LiteralPath $cl) {
        $oldPath = $env:PATH
        try {
            $env:PATH = "$nukeDir;$env:PATH"
            & $cl doctor
            if ($LASTEXITCODE -ne 0) { Write-Warning "rotoist_cli doctor exited $LASTEXITCODE" }
        } finally { $env:PATH = $oldPath }
    } else {
        Write-Warning "rotoist_cli.exe not found: $cl"
    }
    $bundle = Join-Path $ProgramRoot 'dist\ofx\Rotoist.ofx.bundle'
    $win = Join-Path $bundle 'Contents\Win64'
    $lic = Join-Path $bundle 'Contents\Resources\Licenses'
    if (Test-Path -LiteralPath $bundle) {
        $files = @(Get-ChildItem -LiteralPath $bundle -Recurse -File)
        $mb = [math]::Round((($files | Measure-Object Length -Sum).Sum / 1MB), 1)
        $dlls = @(Get-ChildItem -LiteralPath $win -Filter '*.dll' -File -ErrorAction SilentlyContinue).Count
        $licFiles = @(Get-ChildItem -LiteralPath $lic -Recurse -File -ErrorAction SilentlyContinue).Count
        Write-Host "[build] bundle: $(($files).Count) files, $mb MB · $dlls DLLs · $licFiles licence files"
        Write-Host "[build]   $win\Rotoist.ofx $(if (Test-Path (Join-Path $win 'Rotoist.ofx')) { 'ok' } else { 'MISSING' })"
    } else {
        Write-Warning "bundle not found: $bundle"
    }
    $vcpkg = Join-Path $ProgramRoot 'third_party\vcpkg_installed\x64-windows\bin\OpenImageIO.dll'
    Write-Host "[build] OIIO runtime: $(if (Test-Path -LiteralPath $vcpkg) { 'ok' } else { 'MISSING' }) ($vcpkg)"
    $ort = Join-Path $ProgramRoot 'third_party\onnxruntime\onnxruntime-win-x64-gpu_cuda12-1.32.0\lib\rotoist_ort.dll'
    Write-Host "[build] ORT runtime : $(if (Test-Path -LiteralPath $ort) { 'ok' } else { 'MISSING' }) ($ort)"
    $instCfg = Join-Path $env:USERPROFILE '.nuke\Rotoist\rotoist_config.json'
    if (Test-Path -LiteralPath $instCfg) {
        try {
            $cfg = Get-Content -LiteralPath $instCfg -Raw -Encoding UTF8 | ConvertFrom-Json
            Write-Host "[build] installed loader: v$($cfg.version) program_root=$($cfg.program_root)"
        } catch { Write-Warning "cannot read $instCfg" }
    } else {
        Write-Host '[build] installed loader: not installed (run scripts\install_rotoist.ps1)'
    }
}
Write-Host '[build] done'
