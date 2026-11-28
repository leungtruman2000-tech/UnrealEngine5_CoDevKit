<#
.SYNOPSIS
    CoDevKit build-machine check: validate assets against the budget and audit levels, headless, with JUnit output.

.DESCRIPTION
    1. Validate: every texture, static mesh and material under -Paths (default: the budget's content roots) through
       the same per-asset rules artists see on save (codevkit.validate).
    2. Audit: each map in -Maps (level-wide rules: actor/primitive counts, repeated meshes, texture memory, ...).

    Writes to -OutDir (default <Project>\Saved\CoDevKit\CI):
      codevkit-validate.junit.xml, codevkit-audit.junit.xml   -> publish as test results in Jenkins/GitLab/TeamCity/GitHub
      summary.md                                               -> attach or post as a build comment
    Exit code: 0 = pass, 1 = findings at or above -FailOn, 2 = a step failed to run.

    Typical CI step (after syncing and building the editor):
      powershell -File Plugins\CoDevKit\Scripts\RunCI.ps1 -Project Game.uproject -Maps /Game/Maps/City -OutDir ci-results

.EXAMPLE
    .\RunCI.ps1 -Project D:\Proj\Game.uproject -Paths /Game/Environment -Maps /Game/Maps/City,/Game/Maps/Docks
#>
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [string[]]$Paths = @(),
    [string[]]$Maps = @(),
    [ValidateSet("error", "warning", "never")][string]$FailOn = "error",
    [string]$OutDir = "",
    [string]$Engine = ""
)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\CoDevKitCommon.ps1"

$Project = (Resolve-Path $Project).Path
if (-not $Engine) { $Engine = Resolve-UnrealEditor $Project -Cmd }
if (-not $OutDir) { $OutDir = Join-Path (Split-Path $Project) "Saved\CoDevKit\CI" }
New-Item -ItemType Directory -Force $OutDir | Out-Null
$cli = (Join-Path $PSScriptRoot "..\Content\Python\codevkit\cli.py" | Resolve-Path).Path -replace '\\', '/'
$started = Get-Date
$failed = $false
$broken = $false
$summary = @("# CoDevKit CI", "", "Project: $(Split-Path $Project -Leaf) | fail on: $FailOn | $(Get-Date -Format 'yyyy-MM-dd HH:mm')", "")

function Invoke-Cli([string]$cliArgs) {
    $log = @()
    & $Engine $Project -run=pythonscript "-script=$cli $cliArgs" -unattended -nosplash -nullrhi -stdout -FullStdOutLogOutput -NoLogTimes 2>&1 |
        ForEach-Object { $log += "$_"; if ("$_" -match '^LogPython: Error') { Write-Host "$_" -ForegroundColor Red } }
    $line = $log | Where-Object { $_ -match 'CODEVKIT_RESULT (\{.*\})' } | Select-Object -Last 1
    if (-not $line) { return $null }
    return ($line -replace '.*CODEVKIT_RESULT ', '') | ConvertFrom-Json
}

function ConvertTo-XmlText([string]$s) { [System.Security.SecurityElement]::Escape($s) }

# 1. Validate assets
$valArgs = "validate --label ci --fail-on $FailOn"
foreach ($p in ($Paths -split ',' | Where-Object { $_ })) { $valArgs += " --path $($p.Trim())" }
Write-Host "CoDevKit CI: validating assets..." -ForegroundColor Cyan
$val = Invoke-Cli $valArgs
if (-not $val) {
    $broken = $true
    $summary += "## Validate", "", "**Did not run** (see Saved\Logs).", ""
} else {
    Copy-Item $val.junit (Join-Path $OutDir "codevkit-validate.junit.xml") -Force
    if ($val.failed) { $failed = $true }
    "Validate: {0} assets, {1} errors, {2} warnings -> {3}" -f $val.assets, $val.counts.error, $val.counts.warning, $(if ($val.failed) { "FAIL" } else { "pass" })
    $summary += "## Validate ($($val.assets) assets)", ""
    $summary += (Get-Content $val.md -Encoding UTF8 | Select-Object -Skip 2)
    $summary += ""
}

# 2. Audit levels
$cases = @()
$auditFailures = 0
foreach ($map in ($Maps -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })) {
    Write-Host "CoDevKit CI: auditing $map..." -ForegroundColor Cyan
    $label = "ci_" + (($map -split '/')[-1] -replace '[^A-Za-z0-9_-]', '_')
    $a = Invoke-Cli "audit --label $label --map $map"
    if (-not $a) {
        $broken = $true
        $cases += "  <testcase classname=`"audit`" name=`"$(ConvertTo-XmlText $map)`"><error message=`"audit did not run`"/></testcase>"
        $summary += "## Audit $map", "", "**Did not run** (see Saved\Logs).", ""
        continue
    }
    $report = Get-Content $a.json -Raw -Encoding UTF8 | ConvertFrom-Json
    $summary += "## Audit $map", "", "$($a.errors) errors, $($a.warnings) warnings, $($a.info) info", ""
    $summary += "| Severity | Rule | Finding |", "|---|---|---|"
    foreach ($f in $report.findings) {
        $summary += "| $($f.severity) | ``$($f.rule)`` | $($f.title) |"
        $isFail = ($FailOn -eq "error" -and $f.severity -eq "error") -or ($FailOn -eq "warning" -and $f.severity -in "error", "warning")
        $name = ConvertTo-XmlText "$map [$($f.rule)]"
        $text = ConvertTo-XmlText ("{0}: {1} Why: {2} Fix: {3}" -f $f.title, $f.summary, $f.why, $f.fix)
        if ($isFail) {
            $auditFailures++; $failed = $true
            $cases += "  <testcase classname=`"audit`" name=`"$name`"><failure message=`"$(ConvertTo-XmlText $f.title)`" type=`"$($f.severity)`">$text</failure></testcase>"
        } else {
            $cases += "  <testcase classname=`"audit`" name=`"$name`"><system-out>$($f.severity): $text</system-out></testcase>"
        }
    }
    if (-not $report.findings) { $cases += "  <testcase classname=`"audit`" name=`"$(ConvertTo-XmlText $map)`"/>" }
    $summary += ""
    "Audit {0}: {1} errors, {2} warnings" -f $map, $a.errors, $a.warnings
}
if ($Maps.Count -gt 0) {
    $xml = "<?xml version=`"1.0`" encoding=`"UTF-8`"?>`n<testsuites>`n<testsuite name=`"CoDevKit audit`" tests=`"$($cases.Count)`" failures=`"$auditFailures`">`n" + ($cases -join "`n") + "`n</testsuite>`n</testsuites>`n"
    [IO.File]::WriteAllText((Join-Path $OutDir "codevkit-audit.junit.xml"), $xml, (New-Object Text.UTF8Encoding $false))
}

$result = if ($broken) { "ERROR (a step did not run)" } elseif ($failed) { "FAIL" } else { "PASS" }
$summary = @("**Result: $result** ($([int]((Get-Date) - $started).TotalSeconds) s)", "") + $summary
[IO.File]::WriteAllText((Join-Path $OutDir "summary.md"), ($summary -join "`n") + "`n", (New-Object Text.UTF8Encoding $false))
"Result: $result  ->  $OutDir"
if ($broken) { exit 2 }
exit ([int]$failed)
