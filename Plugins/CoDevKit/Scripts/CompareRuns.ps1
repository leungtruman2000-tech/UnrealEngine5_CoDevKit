<#
.SYNOPSIS
    Compares two benchmark run sets (or two audits) and writes a before/after report.

.DESCRIPTION
    Benchmark: every run with the -Before label vs every run with the -After label in
    <Project>\Saved\CoDevKit\Bench. A change is called significant only when the two sets' run ranges
    don't overlap and the difference exceeds a floor (see Docs/Compare.md). Runs flagged unreliable by the
    benchmark preflight/telemetry are excluded. If the after-set has one tier, its numbers are checked
    against that tier's frame targets in the project budget.

    Audit: two audit JSON files -> rules resolved / new / improved / regressed, and summary deltas.

    Reports go to <Project>\Saved\CoDevKit\Compare as JSON, Markdown and HTML.

.EXAMPLE
    .\CompareRuns.ps1 -Project D:\Proj\Game.uproject -Before baseline -After instanced -Open

.EXAMPLE
    .\CompareRuns.ps1 -Project D:\Proj\Game.uproject -AuditBefore a.json -AuditAfter b.json
#>
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [string]$Before = "",
    [string]$After = "",
    [string]$AuditBefore = "",
    [string]$AuditAfter = "",
    [double]$MinDeltaMs = 0.1,
    [double]$MinPct = 0.01,
    [switch]$IncludeUnreliable,
    [switch]$IncludeUnverified,   # runs recorded before reliability sidecars existed
    [switch]$Open
)
$ErrorActionPreference = "Stop"
. "$PSScriptRoot\CoDevKitCommon.ps1"

$Project = (Resolve-Path $Project).Path
$projectDir = Split-Path $Project
$python = Resolve-EnginePython $Project
$compare = Join-Path $PSScriptRoot "..\Content\Python\codevkit\compare.py"

if ($AuditBefore -and $AuditAfter) {
    $cliArgs = @("audit", "--before", (Resolve-Path $AuditBefore).Path, "--after", (Resolve-Path $AuditAfter).Path,
                 "--out", (Join-Path $projectDir "Saved\CoDevKit\Compare"))
} elseif ($Before -and $After) {
    $cliArgs = @("bench", "--dir", (Join-Path $projectDir "Saved\CoDevKit\Bench"), "--before", $Before, "--after", $After,
                 "--project", $projectDir, "--min-delta-ms", $MinDeltaMs, "--min-pct", $MinPct,
                 "--out", (Join-Path $projectDir "Saved\CoDevKit\Compare"))
    if ($IncludeUnreliable) { $cliArgs += "--include-unreliable" }
    if ($IncludeUnverified) { $cliArgs += "--include-unverified" }
} else {
    throw "Pass -Before/-After (benchmark labels) or -AuditBefore/-AuditAfter (audit JSON files)."
}

$prevEncoding = [Console]::OutputEncoding
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8   # compare.py prints UTF-8 (arrows, icons)
try { $output = & $python -I $compare @cliArgs } finally { [Console]::OutputEncoding = $prevEncoding }
# Console: everything up to the per-shot detail (the reports have it all).
$shown = @()
foreach ($l in $output) { if ($l -match '^## GPU passes' -or $l -match '^CODEVKIT_RESULT ') { break }; $shown += $l }
$shown | Write-Host
$line = $output | Where-Object { $_ -match '^CODEVKIT_RESULT ' } | Select-Object -Last 1
if (-not $line) { throw "Compare failed (no result)." }
$status = ($line -replace '^CODEVKIT_RESULT ', '') | ConvertFrom-Json
"Reports:"
"  HTML: $($status.html)"
"  MD:   $($status.md)"
"  JSON: $($status.json)"
if ($Open) { Start-Process $status.html }
