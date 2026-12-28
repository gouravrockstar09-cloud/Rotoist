<#
.SYNOPSIS
  Rotoist uninstaller: removes only Rotoist-owned additions.

.DESCRIPTION
  * removes %USERPROFILE%\.nuke\Rotoist (loader folder, config, backups)
  * removes the Rotoist-marked pluginAddPath line from %USERPROFILE%\.nuke\init.py (all other lines untouched)
  * removes the Rotoist entry from the user OFX_PLUGIN_PATH variable, or the copied
    C:\Program Files\Common Files\OFX\Plugins\Rotoist.ofx.bundle (per install_state.json)
  * optional -RemoveCache: deletes <program>\cache\Rotoist\jobs and \logs (fixtures / other folders stay)
  CorridorKey, Cattery, NukeSurvivalToolkit, comfyui2nuke and other OFX bundles are never touched.
#>
[CmdletBinding()]
param(
    [string]$NukeUserDir = '',
    [string]$CommonOfx = 'C:\Program Files\Common Files\OFX\Plugins',
    [switch]$RemoveCache
)
$ErrorActionPreference = 'Stop'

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

if (-not $NukeUserDir) { $NukeUserDir = Join-Path $env:USERPROFILE '.nuke' }
$loader = Join-Path $NukeUserDir 'Rotoist'
$statePath = Join-Path $loader 'install_state.json'
$state = $null
if (Test-Path -LiteralPath $statePath) {
    try { $state = Get-Content -LiteralPath $statePath -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $state = $null }
}

$removed = @()

# ---- 1. user OFX_PLUGIN_PATH / Common Files bundle -------------------------------------------
$envEntry = $null; $commonBundle = $null; $programRoot = ''
if ($state) {
    $envEntry = $state.ofx_env_entry
    $commonBundle = $state.common_bundle
    $programRoot = [string]$state.program_root
}
if ($envEntry) {
    $cur = [Environment]::GetEnvironmentVariable('OFX_PLUGIN_PATH', 'User')
    if ($cur) {
        $parts = @($cur -split ';' | Where-Object { $_ -and $_.Trim() })
        $keep = @($parts | Where-Object { (NormPath $_) -ne (NormPath $envEntry) })
        if ($keep.Count -ne $parts.Count) {
            if ($keep.Count -eq 0) { [Environment]::SetEnvironmentVariable('OFX_PLUGIN_PATH', $null, 'User') }
            else { [Environment]::SetEnvironmentVariable('OFX_PLUGIN_PATH', ($keep -join ';'), 'User') }
            Send-EnvChange
            $removed += "user OFX_PLUGIN_PATH entry $envEntry"
        }
    }
}
if ($commonBundle -or (Test-Path -LiteralPath (Join-Path $CommonOfx 'Rotoist.ofx.bundle'))) {
    $dest = if ($commonBundle) { $commonBundle } else { Join-Path $CommonOfx 'Rotoist.ofx.bundle' }
    if (Test-Path -LiteralPath $dest) {
        try {
            Remove-Item -LiteralPath $dest -Recurse -Force
            $removed += "common OFX bundle $dest"
        } catch {
            Write-Warning "[Rotoist] could not remove ${dest}: $($_.Exception.Message) (run elevated)"
        }
    }
}

# ---- 2. init.py Rotoist-marked line(s) --------------------------------------------------------
$initPy = Join-Path $NukeUserDir 'init.py'
if (Test-Path -LiteralPath $initPy) {
    $raw = [IO.File]::ReadAllText($initPy, [Text.Encoding]::UTF8)
    $nl = if ($raw.Contains("`r`n")) { "`r`n" } else { "`n" }
    $hadTrailing = $raw.EndsWith("`n")
    $body = $raw.TrimEnd("`r", "`n")
    $lines = if ($body.Length -gt 0) { $body -split "`r?`n" } else { @() }
    $keep = @($lines | Where-Object { $_ -notmatch '(?i)Rotoist' -or $_ -notmatch 'pluginAddPath' })
    if ($keep.Count -ne $lines.Count) {
        $text = ($keep -join $nl) + $(if ($hadTrailing -and $keep.Count -gt 0) { $nl } else { '' })
        Write-Utf8NoBom $initPy $text
        $removed += "init.py Rotoist line(s): $($lines.Count - $keep.Count)"
    }
}

# ---- 3. loader folder ---------------------------------------------------------------------------
if (Test-Path -LiteralPath $loader) {
    Remove-Item -LiteralPath $loader -Recurse -Force
    $removed += "loader folder $(Fwd $loader)"
}

# ---- 4. optional job cache ----------------------------------------------------------------------
if ($RemoveCache -and $programRoot) {
    foreach ($sub in 'jobs', 'logs') {
        $p = Join-Path (Join-Path $programRoot 'cache\Rotoist') $sub
        if (Test-Path -LiteralPath $p) { Remove-Item -LiteralPath $p -Recurse -Force -ErrorAction SilentlyContinue; $removed += "cache $(Fwd $p)" }
    }
}

if ($removed.Count -eq 0) { Write-Host "[Rotoist] nothing to remove (not installed?)" }
else { foreach ($r in $removed) { Write-Host "[Rotoist] removed $r" } }
Write-Host "[Rotoist] uninstall complete - existing tools untouched. Restart Nuke to unload the node."
