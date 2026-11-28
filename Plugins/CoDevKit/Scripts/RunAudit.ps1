<#
.SYNOPSIS
    Runs a CoDevKit audit headlessly (no editor window) and prints the findings summary.

.DESCRIPTION
    Starts UnrealEditor-Cmd with the Python commandlet, loads the map, audits it against the budget
    (plugin defaults + <Project>\Config\CoDevKit\Budget.json + optional -Budget), and writes
    JSON / Markdown / HTML reports to <Project>\Saved\CoDevKit\Audit.

    Headless runs skip rules that need compiled shaders (materials.instruction_count); run the
    audit from the editor for those.

    Exit code: 0 = no findings at or above -FailOn, 1 = findings at or above -FailOn, 2 = the audit failed to run.

.EXAMPLE
    .\RunAudit.ps1 -Project D:\Proj\Game.uproject -Map /Game/Maps/City -Label baseline

.EXAMPLE
    .\RunAudit.ps1 -Project D:\Proj\Game.uproject -Map /Game/Maps/City -FailOn warning -Open
#>
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [string]$Map = "",
    [string]$Label = "audit",
    [string]$Budget = "",
    [ValidateSet("error", "warning", "never")][string]$FailOn = "error",
    [switch]$Open,             # open the HTML report when done
    [string]$Engine = ""       # path to UnrealEditor-Cmd.exe; resolved from EngineAssociation when empty
)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\CoDevKitCommon.ps1"

$Project = (Resolve-Path $Project).Path
if (-not $Engine) { $Engine = Resolve-UnrealEditor $Project -Cmd }
$cli = (Join-Path $PSScriptRoot "..\Content\Python\codevkit\cli.py" | Resolve-Path).Path -replace '\\', '/'

$cliArgs = "audit --label $Label"
if ($Map) { $cliArgs += " --map $Map" }
if ($Budget) { $cliArgs += " --budget " + ((Resolve-Path $Budget).Path -replace '\\', '/') }

Write-Host "CoDevKit audit '$Label' -> $(if ($Map) { $Map } else { '(startup map)' })"
$log = @()
& $Engine $Project -run=pythonscript "-script=$cli $cliArgs" -unattended -nosplash -nullrhi -stdout -FullStdOutLogOutput -NoLogTimes 2>&1 |
    ForEach-Object { $log += "$_"; if ("$_" -match '^LogPython: Error') { Write-Host "$_" -ForegroundColor Red } }

$line = $log | Where-Object { $_ -match 'CODEVKIT_RESULT (\{.*\})' } | Select-Object -Last 1
if (-not $line) {
    Write-Error "The audit did not produce a result (Python errors above; full log in Saved\Logs)."
    exit 2
}
$status = ($line -replace '.*CODEVKIT_RESULT ', '') | ConvertFrom-Json
$report = Get-Content $status.json -Raw | ConvertFrom-Json

"{0} errors, {1} warnings, {2} info  ({3}s)" -f $status.errors, $status.warnings, $status.info, $report.summary.duration_s
$report.findings | ForEach-Object {
    [pscustomobject]@{ Severity = $_.severity; Rule = $_.rule; Finding = $_.title; AutoFix = $_.auto_fix }
} | Format-Table -AutoSize -Wrap
"Reports:"
"  HTML: $($status.html)"
"  MD:   $($status.md)"
"  JSON: $($status.json)"
if ($Open) { Start-Process $status.html }

$fail = switch ($FailOn) { "error" { $status.errors -gt 0 } "warning" { ($status.errors + $status.warnings) -gt 0 } default { $false } }
exit ([int]$fail)
