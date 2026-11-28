<#
.SYNOPSIS
    Runs the CoDevKit camera benchmark in a standalone -game process and prints a summary.

.DESCRIPTION
    Launches the project's map without the editor, runs `codev.bench`, waits for it to quit,
    then prints the median table from the JSON it wrote to <Project>\Saved\CoDevKit\Bench.
    The map must contain camera actors tagged "Bench:<ShotName>" (see Docs/Benchmark.md).
    Close the Unreal Editor first: it competes for CPU/GPU and locks the project binaries.

.EXAMPLE
    .\RunBenchmark.ps1 -Project D:\Proj\Game.uproject -Map /Game/Maps/City -Label baseline

.EXAMPLE
    .\RunBenchmark.ps1 -Project D:\Proj\Game.uproject -Map /Game/Maps/City -Label tiers -Tiers Epic,High,Low

.EXAMPLE
    .\RunBenchmark.ps1 -Project D:\Proj\Game.uproject -Map /Game/Maps/City -Label views -Views "shadercomplexity,nanite:Overdraw,nanite:RasterMode"
#>
param(
    [Parameter(Mandatory = $true)][string]$Project,
    [Parameter(Mandatory = $true)][string]$Map,
    [string]$Label = "run",
    [int]$Frames = 300,
    [int]$Warmup = 180,
    [string]$Res = "1920x1080",
    [string]$Tag = "Bench",
    [ValidateSet("Low", "Medium", "High", "Epic", "Cinematic")][string]$Tier = "Epic",  # scalability tier, always applied
    [string[]]$Tiers = @(),    # run once per tier, labels "<Label>_<Tier>" (e.g. -Tiers Epic,High,Low)
    [int]$Repeat = 1,          # runs per tier with the same label = a run *set* for CompareRuns.ps1 (use >= 3)
    [string]$AltLabel = "",    # interleave: alternate runs between this config and an "alt" one (A,B,A,B…, -Repeat each)
    [string]$AltMap = "",      #   alt map (default: same map)
    [string]$AltTier = "",     #   alt tier (default: same tier)
    [string]$AltExtra = $null, #   alt console commands (default: same as -Extra), e.g. weather off vs on
    [string]$AltSwap = "",     #   swap manifest (Retrofit backup swap.json): alt runs use the 'alt' (original) asset files
                               #   in place of 'target' — benchmarks original vs retrofitted assets interleaved
    [double]$CpuBusyPct = 30,  # preflight: overall CPU utility at/above this blocks the run (background work)
    [string]$Views = "",       # debug views captured per shot after sampling: view modes ("shadercomplexity", "quadoverdraw",
                               # "lightcomplexity") and Nanite visualizations ("nanite:Overdraw", "nanite:RasterMode", ...)
    [switch]$NoCsv,            # skip the CSV profiler capture (per-pass GPU timings, memory)
    [switch]$Trace,            # also record an Unreal Insights trace (cpu,gpu,frame,bookmark,memory) next to the results
    [string]$Extra = "",       # extra console commands, comma separated, run before the benchmark
    [string]$Engine = "",      # path to UnrealEditor.exe; resolved from EngineAssociation when empty
    [double]$GpuBusyPct = 10,  # preflight: other processes at/above this 3D-engine utilisation block the run
    [double]$GpuNotePct = 2,   # preflight: other processes between this and GpuBusyPct are recorded as notes only
    [string[]]$IgnoreProcesses = @(),  # extra process names the preflight should not count as GPU users
    [int]$PreflightRetries = 4,       # re-check a failed preflight this many times before giving up
    [int]$PreflightRetryWait = 30,    # seconds between re-checks
    [switch]$Force             # run even if the preflight check finds problems
)
$ErrorActionPreference = "Stop"

if ($Tiers.Count -gt 0) {
    # One run per scalability tier; every other parameter is passed through.
    $passThrough = @{} + $PSBoundParameters
    $passThrough.Remove("Tiers") | Out-Null
    foreach ($t in ($Tiers -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })) {
        $passThrough.Tier = $t
        $passThrough.Label = "${Label}_$t"
        Write-Host "`n=== Tier $t ===" -ForegroundColor Cyan
        & $PSCommandPath @passThrough
    }
    return
}

if ($AltLabel) {
    # Interleaved A/B: A,B,A,B… so machine drift (thermals, boost, background work) hits both sides equally.
    # CompareRuns.ps1 detects the alternation and uses a paired comparison.
    $a = @{} + $PSBoundParameters
    foreach ($k in "AltLabel", "AltMap", "AltTier", "AltExtra", "AltSwap", "Repeat") { $a.Remove($k) | Out-Null }
    $b = @{} + $a
    $b.Label = $AltLabel
    if ($AltMap) { $b.Map = $AltMap }
    if ($AltTier) { $b.Tier = $AltTier }
    if ($PSBoundParameters.ContainsKey("AltExtra")) { $b.Extra = $AltExtra }
    $swapFiles = @()
    if ($AltSwap) {
        $swapFiles = @((Get-Content -LiteralPath $AltSwap -Raw -Encoding UTF8 | ConvertFrom-Json).files)
        foreach ($s in $swapFiles) {
            if (-not (Test-Path -LiteralPath $s.target) -or -not (Test-Path -LiteralPath $s.alt)) { throw "AltSwap: missing $($s.target) or $($s.alt)" }
        }
        Write-Host "AltSwap: '$AltLabel' runs use $($swapFiles.Count) original asset file(s) from $(Split-Path $AltSwap)"
    }
    for ($i = 1; $i -le [math]::Max(1, $Repeat); $i++) {
        Write-Host "`n--- Pair $i of ${Repeat}: '$Label' ---" -ForegroundColor Cyan
        & $PSCommandPath @a
        Write-Host "`n--- Pair $i of ${Repeat}: '$AltLabel' ---" -ForegroundColor Cyan
        $held = @()
        try {
            foreach ($s in $swapFiles) {  # keep the current file aside, put the alt version in its place
                $keep = "$($s.target).cdkswap"
                Copy-Item -LiteralPath $s.target -Destination $keep -Force
                $held += [pscustomobject]@{ target = $s.target; keep = $keep }
                Copy-Item -LiteralPath $s.alt -Destination $s.target -Force
            }
            & $PSCommandPath @b
        } finally {
            foreach ($h in $held) { Move-Item -LiteralPath $h.keep -Destination $h.target -Force }
        }
    }
    return
}

if ($Repeat -gt 1) {
    # A run set: same label, same settings, back to back. CompareRuns.ps1 uses the spread between them.
    $passThrough = @{} + $PSBoundParameters
    $passThrough.Repeat = 1
    for ($i = 1; $i -le $Repeat; $i++) {
        Write-Host "`n--- Run $i of $Repeat ('$Label') ---" -ForegroundColor Cyan
        & $PSCommandPath @passThrough
    }
    return
}

# Windows components that always draw something and can't be closed; never treated as competing GPU users.
$SystemGpuProcesses = @("dwm", "csrss", "explorer", "System", "Idle", "ShellExperienceHost", "StartMenuExperienceHost",
                        "SearchHost", "TextInputHost", "LockApp", "audiodg")

$script:PreflightNotes = @()

function Test-Preflight([double]$Threshold, [double]$NoteThreshold, [string[]]$Ignore, [double]$CpuThreshold) {
    # Returns a list of human-readable problems that would invalidate a benchmark.
    # Light GPU users (NoteThreshold..Threshold) are recorded in $script:PreflightNotes instead.
    $problems = @()

    # Overall CPU load (render/game thread timings are CPU-bound and sensitive to background work).
    # Get-Counter occasionally throws a terminating "negative denominator" error even with SilentlyContinue: retry.
    $cpu = $null
    for ($try = 0; $try -lt 3 -and -not $cpu; $try++) {
        try { $cpu = Get-Counter '\Processor Information(_Total)\% Processor Utility' -SampleInterval 1 -MaxSamples 3 -ErrorAction Stop } catch { $cpu = $null }
    }
    if ($cpu) {
        $util = [math]::Round(($cpu.CounterSamples.CookedValue | Measure-Object -Average).Average, 1)
        if ($util -ge $CpuThreshold) {
            $top = (Get-Process | Sort-Object CPU -Descending | Select-Object -First 3 | ForEach-Object { $_.ProcessName }) -join ", "
            $problems += "CPU busy: $util% overall utility before the run (threshold $CpuThreshold%). Biggest CPU users overall: $top."
        } elseif ($util -ge 10) {
            $script:PreflightNotes += "CPU at $util% overall utility before the run."
        }
    }

    $battery = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($battery -and $battery.BatteryStatus -eq 1) {
        $problems += "Running on battery ($($battery.EstimatedChargeRemaining)%). Plug in; laptops clock down on battery."
    }

    # Per-process 3D engine utilisation (Windows GPU performance counters, vendor-agnostic).
    $samples = Get-Counter '\GPU Engine(*engtype_3D)\Utilization Percentage' -SampleInterval 1 -MaxSamples 2 -ErrorAction SilentlyContinue
    if ($samples) {
        $busy = $samples.CounterSamples | Where-Object CookedValue -ge $NoteThreshold | ForEach-Object {
            if ($_.InstanceName -match 'pid_(\d+)_') { [pscustomobject]@{ Pid = [int]$Matches[1]; Pct = $_.CookedValue } }
        } | Where-Object { $_.Pid -ne $PID } | Group-Object Pid
        foreach ($g in $busy) {
            $proc = Get-Process -Id $g.Name -ErrorAction SilentlyContinue
            $pct = [math]::Round(($g.Group | Measure-Object Pct -Maximum).Maximum, 1)
            $name = if ($proc) { $proc.ProcessName } else { "pid $($g.Name)" }
            if ($Ignore -contains $name) { continue }
            if ($pct -lt $Threshold) {
                $script:PreflightNotes += "Light GPU use by '$name' (pid $($g.Name)) at $pct% 3D (below the $Threshold% block threshold)."
                continue
            }
            $problems += "GPU in use by '$name' (pid $($g.Name)) at $pct% 3D. Close it; it competes with the benchmark."
        }
    }
    return $problems
}

. "$PSScriptRoot\CoDevKitCommon.ps1"

$Project = (Resolve-Path $Project).Path
if (-not $Engine) { $Engine = Resolve-UnrealEditor $Project }
$BenchDir = Join-Path (Split-Path $Project) "Saved\CoDevKit\Bench"
$w, $h = $Res -split "x"

if (Get-Process UnrealEditor -ErrorAction SilentlyContinue) {
    throw "An Unreal Editor is running. Close it before benchmarking (it skews results and locks binaries)."
}

$problems = @(Test-Preflight $GpuBusyPct $GpuNotePct ($SystemGpuProcesses + $IgnoreProcesses) $CpuBusyPct)
# Short spikes (an app syncing, a chat client) shouldn't kill a 40-minute set: wait and re-check a few times.
for ($retry = 1; $problems.Count -gt 0 -and -not $Force -and $retry -le $PreflightRetries; $retry++) {
    Write-Host "preflight: $($problems -join ' | ') - re-checking in $PreflightRetryWait s ($retry/$PreflightRetries)"
    Start-Sleep -Seconds $PreflightRetryWait
    $script:PreflightNotes = @()
    $problems = @(Test-Preflight $GpuBusyPct $GpuNotePct ($SystemGpuProcesses + $IgnoreProcesses) $CpuBusyPct)
}
$script:PreflightNotes | ForEach-Object { Write-Host "note: $_" }
if ($problems.Count -gt 0) {
    $problems | ForEach-Object { Write-Warning $_ }
    if (-not $Force) { throw "Preflight failed ($($problems.Count) problem(s)). Fix them, or pass -Force to run anyway (results will be flagged)." }
    Write-Warning "Running anyway (-Force). Results are flagged as unreliable."
}

$before = Get-Date
$tierLevels = @{ Low = 0; Medium = 1; High = 2; Epic = 3; Cinematic = 4 }
# Always set the tier: `scalability` persists to GameUserSettings.ini, so an unset tier would inherit the
# previous run's. Screen percentage is pinned to 100 afterwards so tiers compare feature cost at equal resolution.
$pre = "r.VSync 0, t.MaxFPS 0, scalability $($tierLevels[$Tier]), r.ScreenPercentage 100"
if ($Extra) { $pre = "$pre, $Extra" }
$bench = "codev.bench label=$Label frames=$Frames warmup=$Warmup tag=$Tag csv=$([int](-not $NoCsv))"
if ($Views) { $bench = "$bench views=$(($Views -replace '\s', '') -replace ',', '+')" }  # -ExecCmds splits on ','
$cmds = "$pre, $bench"
$arguments = @("`"$Project`"", $Map, "-game", "-windowed", "-ResX=$w", "-ResY=$h", "-nosound", "-NoVerifyGC",
               "-nosplash", "-unattended", "-ExecCmds=`"$cmds`"", "-log=CoDevKitBench_$Label.log")
if (-not $NoCsv) { $arguments += "-csvGpuStats" }
if ($Trace) {
    New-Item -ItemType Directory -Force $BenchDir | Out-Null
    $traceFile = Join-Path $BenchDir ("{0}_{1}.utrace" -f $Label, (Get-Date -Format "yyyyMMdd_HHmmss"))
    # No memory channel by default: it produced >1 GB for a short run. Traces add overhead — investigate with
    # them, never take numbers from a traced run.
    $arguments += @("-trace=cpu,gpu,frame,bookmark", "-tracefile=`"$traceFile`"")
}

# The run changes the project's GameUserSettings.ini (scalability); restore it afterwards so the user's
# editor/PIE settings are untouched.
$userSettings = Join-Path (Split-Path $Project) "Saved\Config\WindowsEditor\GameUserSettings.ini"
$userSettingsBackup = if (Test-Path $userSettings) { Get-Content $userSettings -Raw } else { $null }

Write-Host "CoDevKit benchmark '$Label' -> $Map at $Res"
Write-Host "Engine: $Engine"

# GPU telemetry during the run (NVIDIA only, via nvidia-smi): catches clock/power locks that
# the preflight can't see because the GPU looks idle before the run starts.
# CPU telemetry: relative processor performance (100% = base clock; >100% = boosting). A falling value over a set of
# runs explains render/game-thread drift.
$cpuJob = Start-Job {
    while ($true) {
        (Get-Counter '\Processor Information(_Total)\% Processor Performance','\Processor Information(_Total)\% Processor Utility' -ErrorAction SilentlyContinue).CounterSamples |
            ForEach-Object { "{0}={1}" -f ($_.Path -split '\\')[-1], $_.CookedValue }
        Start-Sleep -Seconds 2
    }
}

$telemetryJob = $null
if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $telemetryJob = Start-Job {
        while ($true) {
            nvidia-smi --query-gpu=utilization.gpu,clocks.gr,clocks.max.gr,power.draw,enforced.power.limit,temperature.gpu,clocks_event_reasons.active --format=csv,noheader,nounits
            Start-Sleep -Seconds 2
        }
    }
}

try {
    $proc = Start-Process $Engine -ArgumentList $arguments -PassThru
    $proc.WaitForExit()
} finally {
    if ($userSettingsBackup -ne $null) { Set-Content $userSettings $userSettingsBackup -NoNewline -Encoding utf8 }
    elseif (Test-Path $userSettings) { Remove-Item $userSettings -Confirm:$false }
}

Stop-Job $cpuJob
$cpuLines = Receive-Job $cpuJob
Remove-Job $cpuJob
$perf = @($cpuLines | Where-Object { $_ -match '^% processor performance=' } | ForEach-Object { [double]($_ -split '=')[1] })
$utilRun = @($cpuLines | Where-Object { $_ -match '^% processor utility=' } | ForEach-Object { [double]($_ -split '=')[1] })
$cpuTelemetry = $null
if ($perf.Count -gt 0) {
    $cpuTelemetry = [ordered]@{
        samples = $perf.Count
        median_performance_pct = ($perf | Sort-Object)[[int]($perf.Count / 2)]
        min_performance_pct = ($perf | Measure-Object -Minimum).Minimum
        median_utility_pct = if ($utilRun.Count) { ($utilRun | Sort-Object)[[int]($utilRun.Count / 2)] } else { $null }
    }
}

$telemetry = $null
if ($telemetryJob) {
    Stop-Job $telemetryJob
    # nvidia-smi prints "[N/A]" for fields a GPU/driver doesn't report; treat those as 0.
    function ConvertTo-Num([string]$s) { $v = 0.0; if ([double]::TryParse($s.Trim(), [ref]$v)) { $v } else { 0.0 } }
    $rows = Receive-Job $telemetryJob | ForEach-Object {
        $f = $_ -split ',\s*'
        if ($f.Count -ge 7) {
            [pscustomobject]@{ util = (ConvertTo-Num $f[0]); clock = (ConvertTo-Num $f[1]); max_clock = (ConvertTo-Num $f[2])
                               power = (ConvertTo-Num $f[3]); power_limit = (ConvertTo-Num $f[4]); temp = (ConvertTo-Num $f[5]); reasons = $f[6].Trim() }
        }
    }
    Remove-Job $telemetryJob
    $busy = @($rows | Where-Object util -ge 80)
    if ($busy.Count -gt 0) {
        $medClock = ($busy.clock | Sort-Object)[[int]($busy.Count / 2)]
        $medPower = ($busy.power | Sort-Object)[[int]($busy.Count / 2)]
        $maxClock = ($busy.max_clock | Measure-Object -Maximum).Maximum
        $telemetry = [ordered]@{
            samples_busy = $busy.Count; median_clock_mhz = $medClock; max_clock_mhz = $maxClock
            median_power_w = $medPower; power_limit_w = $busy[0].power_limit
            max_temp_c = ($busy.temp | Measure-Object -Maximum).Maximum
            clock_ratio = [math]::Round($medClock / [math]::Max(1, $maxClock), 2)
        }
        # Low clocks are normal when a laptop GPU sits at its power limit under heavy load. A *stuck* GPU
        # shows low clocks AND low power draw (seen: 232 MHz at ~7 W of 155 W).
        $powerRatio = if ($busy[0].power_limit -gt 0) { $medPower / $busy[0].power_limit } else { $null }
        $telemetry.power_ratio = if ($powerRatio -ne $null) { [math]::Round($powerRatio, 2) } else { $null }
        $lowPower = if ($powerRatio -ne $null) { $powerRatio -lt 0.5 } else { $medPower -lt 30 }
        if ($telemetry.clock_ratio -lt 0.4 -and $lowPower) {
            $limit = if ($telemetry.power_limit_w -gt 0) { "$($telemetry.power_limit_w) W limit" } else { "limit not reported" }
            $problems += "GPU was busy but clocked at $medClock MHz of $maxClock MHz max (drawing $medPower W, $limit) - it is power/clock limited (vendor power mode, Windows Energy Saver, or a stuck driver state). Numbers are not representative."
        }
    }
}

$result = Get-ChildItem $BenchDir -Filter "${Label}_*.json" -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match "^$([regex]::Escape($Label))_\d{8}_\d{6}\.json$" -and $_.LastWriteTime -gt $before } |
    Sort-Object LastWriteTime | Select-Object -Last 1
if (-not $result) {
    throw "No result JSON was written. Check $(Split-Path $Project)\Saved\Logs\CoDevKitBench_$Label.log"
}

# Sidecar with the preflight outcome, so compare/report tools can flag unreliable runs.
$preflight = [ordered]@{ tier = $Tier; forced = [bool]$Force; reliable = ($problems.Count -eq 0); problems = $problems; notes = $script:PreflightNotes
                         gpu_telemetry = $telemetry; cpu_telemetry = $cpuTelemetry; checked = (Get-Date).ToString("o") }
$preflight | ConvertTo-Json -Depth 4 | Set-Content ($result.FullName -replace '\.json$', '.preflight.json') -Encoding utf8

$j = Get-Content $result.FullName -Raw | ConvertFrom-Json
$e = $j.environment
if ($problems.Count -gt 0) {
    $problems | ForEach-Object { Write-Warning $_ }
    Write-Warning "UNRELIABLE RUN - see $($result.Name -replace '\.json$', '.preflight.json')"
}
if ($telemetry) {
    "GPU under load: {0} MHz of {1} MHz ({2:P0}), {3} W, max {4} C" -f $telemetry.median_clock_mhz, $telemetry.max_clock_mhz,
        $telemetry.clock_ratio, $telemetry.median_power_w, $telemetry.max_temp_c
}
if ($cpuTelemetry) {
    "CPU during run: performance {0:N0}% of base clock (min {1:N0}%), utility {2:N0}%" -f $cpuTelemetry.median_performance_pct,
        $cpuTelemetry.min_performance_pct, $cpuTelemetry.median_utility_pct
}
"{0} | {1} | {2} | {3} | UE {4} | sg.ShadowQuality={5}" -f $j.label, $e.gpu, $e.cpu, $e.resolution, $e.engine, $e.scalability.'sg.ShadowQuality'
$j.shots.PSObject.Properties | ForEach-Object {
    $s = $_.Value
    [pscustomobject]@{
        Shot       = $_.Name
        FrameMs    = [math]::Round($s.frame_ms.median, 2)
        GameMs     = [math]::Round($s.game_ms.median, 2)
        RenderMs   = [math]::Round($s.render_ms.median, 2)
        GpuMs      = [math]::Round($s.gpu_ms.median, 2)
        P99FrameMs = [math]::Round($s.frame_ms.p99, 2)
        Spikes     = $s.hitches.spikes_over_2x_median
        DrawCalls  = [math]::Round($s.draw_calls.median)
        Prims      = [math]::Round($s.primitives.median)
    }
} | Format-Table -AutoSize | Out-String -Width 200 | Write-Host

# Per-pass GPU timings and memory from the CSV profiler capture (engine's bundled Python, stdlib only).
if (-not $NoCsv -and $j.csv) {
    $engineRoot = Split-Path (Split-Path (Split-Path (Split-Path $Engine)))   # ...\Engine\Binaries\Win64\UnrealEditor.exe -> root
    $python = Join-Path $engineRoot "Engine\Binaries\ThirdParty\Python3\Win64\python.exe"
    $profileScript = Join-Path $PSScriptRoot "..\Content\Python\codevkit\profile.py"
    if (Test-Path $python) {
        & $python -I $profileScript $result.FullName | Write-Host
    } else {
        Write-Warning "Engine Python not found at $python; skipping CSV analysis (run codevkit/profile.py manually)."
    }
}
"Result: $($result.FullName)"
