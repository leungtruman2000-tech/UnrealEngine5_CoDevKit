<#
.SYNOPSIS
    Injects a shared material feature (weather) into a project's master materials, headlessly. Dry run by default.

.DESCRIPTION
    Finds the master materials a map uses (or takes -Material paths), checks each one is eligible (surface domain,
    opaque/masked, not unlit, no material attributes, not already retrofitted), and with -Apply inserts the
    feature's material function between each property and its current source. Each master's .uasset is backed up
    to <Project>\Saved\CoDevKit\Retrofit\Backup\<run>\ first; -Revert removes the injection again.

    Measure the cost interleaved against the original files (swap manifest written by -Apply):

        RunBenchmark.ps1 -Map <Map> -Label wx_on -Extra "codev.weather 1 0.6 0" `
                         -AltLabel wx_orig -AltSwap <Backup>\swap.json -Repeat 3
        CompareRuns.ps1 -Before wx_orig -After wx_on

.EXAMPLE
    .\RunRetrofit.ps1 -Project D:\Proj\Game.uproject -Map /Game/Maps/City                    # dry run
.EXAMPLE
    .\RunRetrofit.ps1 -Project D:\Proj\Game.uproject -Material /Game/M_Master -Apply         # apply
.EXAMPLE
    .\RunRetrofit.ps1 -Project D:\Proj\Game.uproject -Material /Game/M_Master -Apply -Revert # undo
#>
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [ValidateSet("weather", "age")][string]$Feature = "weather",
    [string]$Map = "",
    [string[]]$Material = @(),
    [switch]$Apply,
    [switch]$Revert,
    [switch]$BuildAssets,      # (re)build the shipped function + parameter collection only
    [string]$Label = "",
    [string]$Budget = "",
    [string]$Engine = ""
)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\CoDevKitCommon.ps1"

if (-not $Map -and $Material.Count -eq 0 -and -not $BuildAssets) { throw "Pass -Map or -Material" }
$Project = (Resolve-Path $Project).Path
if (-not $Engine) { $Engine = Resolve-UnrealEditor $Project -Cmd }
if (Get-Process UnrealEditor -ErrorAction SilentlyContinue | Where-Object { $_.Path -notmatch '-Cmd' }) {
    Write-Warning "An Unreal Editor is open. Close it first so it doesn't hold or overwrite the materials."
}
$cli = (Join-Path $PSScriptRoot "..\Content\Python\codevkit\cli.py" | Resolve-Path).Path -replace '\\', '/'
$cliArgs = "retrofit $Feature"
if ($BuildAssets) { $cliArgs += " --build-assets" }
if ($Map) { $cliArgs += " --map $Map" }
foreach ($m in ($Material -split ',' | Where-Object { $_ })) { $cliArgs += " --material $($m.Trim())" }
if ($Apply) { $cliArgs += " --apply" }
if ($Revert) { $cliArgs += " --revert" }
if ($Label) { $cliArgs += " --label $Label" }
if ($Budget) { $cliArgs += " --budget " + ((Resolve-Path $Budget).Path -replace '\\', '/') }

Write-Host "CoDevKit retrofit '$Feature'$(if ($Revert) { ' (revert)' }) ($(if ($Apply) { 'APPLY' } else { 'dry run' }))"
$log = @()
& $Engine $Project -run=pythonscript "-script=$cli $cliArgs" -unattended -nosplash -nullrhi -stdout -FullStdOutLogOutput -NoLogTimes 2>&1 |
    ForEach-Object { $log += "$_"; if ("$_" -match '^LogPython: Error') { Write-Host "$_" -ForegroundColor Red } }

$line = $log | Where-Object { $_ -match 'CODEVKIT_RESULT (\{.*\})' } | Select-Object -Last 1
if (-not $line) {
    Write-Error "The retrofit did not produce a result (Python errors above; full log in Saved\Logs)."
    exit 2
}
$status = ($line -replace '.*CODEVKIT_RESULT ', '') | ConvertFrom-Json
if ($status.md) {
    Get-Content $status.md -Encoding UTF8 | ForEach-Object { Write-Host $_ }
    "Report: $($status.md)"
} else { $status | ConvertTo-Json -Compress }
