# Rotoist - sync the installed OFX bundle from the current build (needed only if Nuke was open during the build and
# the post-build copy failed). Closes nothing: run after closing Nuke.
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m5\sync_bundle.ps1
param([string]$ProgramRoot = '')
$ErrorActionPreference = 'Stop'
if (-not $ProgramRoot) { $ProgramRoot = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent }
$ProgramRoot = (Resolve-Path -LiteralPath $ProgramRoot).Path.TrimEnd('\')
$srcOfx = Join-Path $ProgramRoot 'build\core\src\ofx\Release\Rotoist.ofx'
$bundle = Join-Path $ProgramRoot 'dist\ofx\Rotoist.ofx.bundle'
$dstOfx = Join-Path $bundle 'Contents\Win64\Rotoist.ofx'
$lic = Join-Path $bundle 'Contents\Resources\Licenses'
if (-not (Test-Path -LiteralPath $srcOfx)) { throw "built plugin not found: $srcOfx (run scripts\build.ps1)" }
try {
    Copy-Item -LiteralPath $srcOfx -Destination $dstOfx -Force
} catch {
    throw "cannot update $dstOfx - close Nuke (and any process loading Rotoist.ofx) and run this script again. $($_.Exception.Message)"
}
New-Item -ItemType Directory -Force -Path $lic | Out-Null
Copy-Item -LiteralPath (Join-Path $ProgramRoot 'THIRD_PARTY_NOTICES.md') -Destination (Join-Path $lic 'THIRD_PARTY_NOTICES.md') -Force
Copy-Item -LiteralPath (Join-Path $ProgramRoot 'docs\LICENSES.md') -Destination (Join-Path $lic 'LICENSES.md') -Force
Copy-Item -Path (Join-Path $ProgramRoot 'licenses\*') -Destination $lic -Recurse -Force
Write-Host "[Rotoist] installed bundle synced from build: $dstOfx"
Write-Host ("[Rotoist] licence files in bundle: {0}" -f @(Get-ChildItem -LiteralPath $lic -Recurse -File).Count)
