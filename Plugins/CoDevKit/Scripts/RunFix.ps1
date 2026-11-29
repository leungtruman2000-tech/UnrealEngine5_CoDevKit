<#
.SYNOPSIS
    Runs a CoDevKit content fix headlessly. Dry run by default; -Apply writes to a copy of the map.

.DESCRIPTION
    Level fixes: instancing (repeated StaticMeshActors -> instanced components, then empty grouping actors removed),
    empty_actors, lights (mobility + draw distances), legacy_lighting (baked-lighting volumes), decals (fade).
    With -Apply the level and its streaming sublevels are copied (default <Map>_CDK) and the fix is saved there; the
    original files are not modified, so you can benchmark both interleaved and audit both:

        RunBenchmark.ps1 -Map <Map> -Label before -AltMap <Map>_CDK -AltLabel after -Repeat 3
        CompareRuns.ps1 -Before before -After after

    Asset fixes (texture_max_size, material_overrides, nanite_translucent, foliage) change shared assets *in place*
    (foliage: the foliage types, and saves the refreshed level): each backs up every file, writes a
    swap manifest for RunBenchmark.ps1 -AltSwap, and -Revert <report.json> -Apply restores every old value.

    Reports go to <Project>\Saved\CoDevKit\Fix (JSON + Markdown).

.EXAMPLE
    .\RunFix.ps1 -Project D:\Proj\Game.uproject -Fix instancing -Map /Game/Maps/City            # dry run
.EXAMPLE
    .\RunFix.ps1 -Project D:\Proj\Game.uproject -Fix instancing -Map /Game/Maps/City -Apply     # -> /Game/Maps/City_CDK
#>
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [Parameter(Mandatory = $true)][ValidateSet("instancing", "empty_actors", "lights", "legacy_lighting", "decals", "texture_max_size", "material_overrides", "nanite_translucent", "foliage", "default_materials", "material_usage")][string]$Fix,
    [string]$Map = "",
    [string]$Revert = "",      # asset fixes: report JSON of an applied run to undo (with -Apply)
    [ValidateSet("", "nanite_off", "masked")][string]$Option = "",  # nanite_translucent: nanite_off (default) or masked
    [string]$OutMap = "",
    [switch]$Apply,
    [switch]$InPlace,          # modify the source map itself (not recommended; keep originals for comparison)
    [switch]$Overwrite,        # replace an existing OutMap
    [string]$Label = "",
    [string]$Budget = "",
    [string]$Engine = ""
)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\CoDevKitCommon.ps1"

$Project = (Resolve-Path $Project).Path
if (-not $Engine) { $Engine = Resolve-UnrealEditor $Project -Cmd }
if (Get-Process UnrealEditor -ErrorAction SilentlyContinue | Where-Object { $_.Path -notmatch '-Cmd' }) {
    Write-Warning "An Unreal Editor is open. If it has the target map loaded, close it first so the saved map isn't overwritten."
}
$cli = (Join-Path $PSScriptRoot "..\Content\Python\codevkit\cli.py" | Resolve-Path).Path -replace '\\', '/'
if (-not $Map -and -not $Revert) { throw "Pass -Map (or -Revert <report.json> for texture_max_size)" }
$cliArgs = "fix $Fix"
if ($Map) { $cliArgs += " --map $Map" }
if ($Option) { $cliArgs += " --option $Option" }
if ($Revert) { $cliArgs += " --revert " + ((Resolve-Path $Revert).Path -replace '\\', '/') }
if ($Apply) { $cliArgs += " --apply" }
if ($InPlace) { $cliArgs += " --in-place" } elseif ($OutMap) { $cliArgs += " --out-map $OutMap" }
if ($Overwrite) { $cliArgs += " --overwrite" }
if ($Label) { $cliArgs += " --label $Label" }
if ($Budget) { $cliArgs += " --budget " + ((Resolve-Path $Budget).Path -replace '\\', '/') }

Write-Host "CoDevKit fix '$Fix' on $Map ($(if ($Apply) { 'APPLY' } else { 'dry run' }))"
$log = @()
& $Engine $Project -run=pythonscript "-script=$cli $cliArgs" -unattended -nosplash -nullrhi -stdout -FullStdOutLogOutput -NoLogTimes 2>&1 |
    ForEach-Object { $log += "$_"; if ("$_" -match '^LogPython: Error') { Write-Host "$_" -ForegroundColor Red } }

$line = $log | Where-Object { $_ -match 'CODEVKIT_RESULT (\{.*\})' } | Select-Object -Last 1
if (-not $line) {
    Write-Error "The fix did not produce a result (Python errors above; full log in Saved\Logs)."
    exit 2
}
$status = ($line -replace '.*CODEVKIT_RESULT ', '') | ConvertFrom-Json
# Summary only (up to the per-mesh table); the full report is in the .md/.json.
foreach ($l in (Get-Content $status.md -Encoding UTF8)) { if ($l -match '^\| (Mesh|Texture|Foliage type|Actor) \|') { break }; Write-Host $l }
"Report: $($status.md)"
