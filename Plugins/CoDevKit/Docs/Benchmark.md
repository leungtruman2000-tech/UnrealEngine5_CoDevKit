# Benchmark

Repeatable performance numbers for a level: the same cameras, the same warmup, the same sample
count, in a standalone process without the editor.

## Why standalone

Inside the editor the frame is shared with the editor UI, asset tools, Slate, and anything driving the
editor (scripts, MCP calls on the game thread). On the Abandoned Hong Kong test level, editor captures
spiked to 160 ms and draw calls swung between 1,800 and 3,800 between runs. Use the editor capture only
for quick checks.

## Noise floor (measured)

Same machine (RTX 5080 Laptop), same level, six shots, per-shot medians:

| Condition | Spread between runs |
|---|---|
| 3 back-to-back runs, warm machine | ±0.2 ms (~2%) |
| 2 runs right after a reboot (GPU warming 69 → 73 °C) + across days | up to 0.7 ms (~7%) on some shots |

Draw calls and primitives are identical run to run; frame times are not. **Never compare single runs.**
Run each side at least 3 times in the same session, and only claim differences larger than the spread.
(The upcoming compare tool will enforce this.)

## 1. Benchmark cameras

A shot is any `CameraActor` (including `CineCameraActor`) with an actor tag `Bench:<ShotName>`.
Shots run in `ShotName` order, so prefix numbers: `01_HeroStreet`, `02_Closeup`, …

Recommended set per environment (covers different bottlenecks):

| Shot type | Why |
|---|---|
| Hero / street level | What players see most |
| Material close-up | Pixel cost, texture streaming at full mip |
| Narrow space (alley/interior) | Occlusion behaviour, overdraw |
| Vertical / dense props | Many small objects in view |
| Elevated (rooftop) | Long view distance, many primitives |
| Aerial / worst case | Everything in view: primitive count, culling, shadow cost |

Create them from Python (editor):

```python
import unreal, codevkit
codevkit.bench.add_camera("01_HeroStreet", unreal.Vector(13814, 253, 170), unreal.Rotator(0, -4.8, -6.4))
codevkit.bench.pilot("01_HeroStreet")          # look through it
codevkit.bench.screenshot("01_HeroStreet", "D:/tmp/hero.png")
```

`add_camera` uses a 24 mm CineCamera with focus disabled, labels it `BENCH_<ShotName>`, and puts it in the
`_Benchmark` outliner folder. Remember to **save the level**. (Note `unreal.Rotator(roll, pitch, yaw)` argument order.)

A first pass on a level nobody has set up yet (0.13):

```python
plan = codevkit.bench.plan_auto_cameras(max_shots=4)   # nothing spawned yet; [] if the level already has shots
codevkit.bench.add_cameras(plan)                       # then save; apply the plan *before* making the _CDK copy
```

It reuses the authors' camera actors (their showcase views) if the level has any, otherwise places an aerial view
over the level bounds plus ground-level views at eye height (traced onto the geometry). Replace them with deliberate
shots (table above) once you know the level.

### Attributing a pass: show-flag A/B

When the per-pass table points at a category (e.g. Translucency), confirm what's in it with an interleaved run on the
same map where only a show flag differs:

```powershell
RunBenchmark.ps1 -Project <p> -Map <map> -Label fx_on -AltLabel fx_off -AltExtra "ShowFlag.Particles 0" -Repeat 3
```

On Abandoned City this showed five Cascade smoke emitters costing 26.8 → 6.1 ms GPU at one camera (−77 %). Other
useful flags: `ShowFlag.Decals 0`, `ShowFlag.InstancedFoliage 0`, `ShowFlag.Translucency 0`, `ShowFlag.DynamicShadows 0`.

## 2. Run

```powershell
Plugins\CoDevKit\Scripts\RunBenchmark.ps1 -Project <path.uproject> -Map <map> [-Label baseline]
    [-Frames 300] [-Warmup 180] [-Res 1920x1080] [-Tag Bench] [-Extra "<console cmds>"] [-Engine <UnrealEditor.exe>]
```

- Close the editor first (the script refuses to run while `UnrealEditor` is running).
- **Preflight check** — the script also refuses to run when:
  - the machine is on battery, or
  - another process uses the GPU's 3D engine at or above `-GpuBusyPct` (default 10%), read from Windows'
    per-process GPU performance counters (works on any GPU vendor).
  Light users between `-GpuNotePct` (default 2%) and the block threshold — chat apps, browsers — are recorded
  as `notes` but don't block. Windows components that always draw (`dwm`, `explorer`, `csrss`, …) are ignored; add more with
  `-IgnoreProcesses name1,name2`. Pass `-Force` to run anyway; the run is then flagged.
  - overall CPU utility is at or above `-CpuBusyPct` (default 30%; 10–30% is recorded as a note) — render and
    game thread timings are CPU work and sensitive to background load.
- **CPU telemetry during the run**: processor performance (% of base clock; >100% = boosting) and utility, every
  2 s, stored in the sidecar's `cpu_telemetry`. A falling performance figure across a set explains
  render/game-thread drift.
- **GPU telemetry during the run** (NVIDIA, via `nvidia-smi`, every 2 s): if the GPU was busy (≥ 80% load)
  but its median clock was under 40% of its maximum, the run is flagged as power/clock limited.
  This catches what preflight can't see — a GPU that looks idle before the run but is locked to its
  minimum clock under load (vendor power profile, Windows Energy Saver, stuck driver state).
- Every run writes a sidecar `<label>_<timestamp>.preflight.json`:
  `forced`, `reliable`, `problems`, `notes`, `gpu_telemetry` (`median_clock_mhz`, `max_clock_mhz`, `clock_ratio`,
  `median_power_w`, `max_temp_c`, …), `checked`. Compare/report tools must refuse or flag unreliable runs.

*Why both checks exist* — two real failures on the Hong Kong test, each producing numbers that looked
plausible:
1. A game left running in the background (99% GPU): 9 ms frames became 60 ms with a 750 ms p95.
2. After closing it, the GPU stayed locked at **232 MHz of 3,090 MHz, ~7 W** under 99% load: a stable,
   repeatable **54 ms** — six times the real cost, with identical draw calls and primitives. Only clock
   telemetry reveals it. A full Windows restart cleared it (after: 2,500 MHz, ~145 W, 9 ms frames).
- The engine is resolved from the `.uproject` `EngineAssociation` (launcher installs and registered source builds).
- `-Extra` runs console commands before the benchmark, e.g. a scalability tier:
  `-Extra "scalability 1"` or `-Extra "sg.ShadowQuality 1, sg.GlobalIlluminationQuality 1"`.
- Always applied: `r.VSync 0, t.MaxFPS 0, r.ScreenPercentage 100`.
- Laptops: stay plugged in and keep the same power mode between runs you compare.

### The console command

The script launches `-game` with `-ExecCmds="… codev.bench label=<Label> …"`. You can also run it yourself
in PIE or a Development build:

```
codev.bench [frames=300] [warmup=180] [quit=1] [shots=1] [csv=1] [views=a+b] [viewframes=30] [label=run] [tag=Bench]
```

| Arg | Default | Meaning |
|---|---|---|
| `frames` | 300 | Frames sampled per shot |
| `warmup` | 180 | Frames discarded per shot before sampling (streaming, shader compile, TSR/Lumen history) |
| `quit` | 1 | Request exit when finished (set 0 in PIE) |
| `shots` | 1 | Save a PNG per shot (taken 10 frames before sampling starts) |
| `label` | run | Prefix for output files |
| `tag` | Bench | Camera tag prefix (`<tag>:<ShotName>`) |
| `csv` | 1 | Record a CSV profiler capture with per-shot events (per-pass GPU needs `-csvGpuStats` on the command line) |
| `views` | — | `+`-separated debug views captured after each shot's sampling (see 2b) |
| `viewframes` | 30 | Frames to wait in each debug view before its screenshot |

## 2b. Runtime profiling (CSV, tiers, debug views, traces)

Every run also records a **CSV profiler** capture (Unreal's standard runtime profiling format — the same data
Epic's PerfReportTool reads) with `-csvGpuStats`, so each frame carries ~350 stats including **per-pass GPU
timings**. `codev.bench` marks each shot's sampling window with CSV events (`CDK_BEGIN:<Shot>` /
`CDK_END:<Shot>`), and the script runs `codevkit/profile.py` (with the engine's bundled Python) to produce
`<label>_<timestamp>.profile.json` and a console summary:

```
01_HeroStreet  GPU 6.88 ms | top passes: TemporalSuperResolution 1.02, RenderDeferredLighting 0.95, LumenReflections 0.67, ...
               VRAM 4141/15235 MB | textures needed 318 MB | RT pool peak 1708 MB | PSO misses 0
```

| Option | What it adds |
|---|---|
| `-Tier Low\|Medium\|High\|Epic\|Cinematic` (default **Epic**) | Runs `scalability N`. Always applied — the command persists to `GameUserSettings.ini`, so an unset tier would silently inherit the previous run's. Screen percentage is pinned to 100 afterwards so tiers compare *feature* cost at equal resolution. The project's `GameUserSettings.ini` is backed up and restored around every run. |
| `-Tiers Epic,High,Low` | One run per tier, labelled `<Label>_<Tier>`. Tiers are the PC proxies for platform budgets (Epic ≈ high-end PC, High ≈ PS5/XSX performance, Low ≈ Switch 2/Series S). |
| `-Views "<a>,<b>"` | After sampling each shot, screenshots of debug views: classic view modes (`shadercomplexity`, `quadoverdraw`, `lightcomplexity`) and **Nanite visualizations** `nanite:<Mode>` (`Overdraw`, `RasterMode`, `EvaluateWPO`, `PixelProgrammable`, `Clusters`, `Triangles`, …). Taken after sampling, so they never affect timings. |
| `-Trace` | Also records an Unreal Insights trace (`cpu,gpu,frame,bookmark`) with a bookmark per shot window. |
| `-NoCsv` | Skip the CSV capture. |

**`profile.json` per shot:**

| Key | Contents |
|---|---|
| `threads` | frame/game/render/RHI/GPU ms (median, p95) from the CSV's own timers |
| `gpu_passes` | every `GPU/<Pass>` stat: median, p95, share of the GPU frame — sorted by cost |
| `memory` | GPU local used/budget, process physical, `texture_required_mb` (texture memory this view needs at its wanted mips), `texture_cached_unneeded_mb` (resident mips left over from earlier views), non-streaming mips, shader memory, Nanite root data, render-target pool peak, transient memory |
| `hitches` | PSO (pipeline state) cache misses during sampling — the classic first-run shader hitch |

The benchmark JSON itself now also has `p99` per metric and a `hitches` block per shot
(`frames_over_16_7ms`, `frames_over_33_3ms`, `frames_over_50ms`, `spikes_over_2x_median`).

### Reading the debug views

- **Classic shader complexity is not meaningful for Nanite geometry** — all Nanite pixels show one flat colour.
  It still shows masked/translucent/non-Nanite cost (e.g. cables and netting).
- For Nanite scenes use **`nanite:Overdraw`** (how many times pixels are rasterized — dense prop clusters on
  facades light up) and **`nanite:RasterMode`** (hardware vs software rasterisation — small triangles go
  software; masked/WPO materials go programmable).

### Profiling gotchas (learned the hard way)

- `viewmode` is ignored without a **cheat manager** in game, and isn't reached through `GEngine->Exec` —
  `codev.bench` adds cheats and routes commands through the player controller when views are requested.
- `-ExecCmds` splits on commas, so view lists are passed to `codev.bench` with `+` (the script converts).
- **Traces distort timings**: a traced run's render thread was ~2× slower, and the `memory` channel wrote
  >1 GB in seconds. Use traces to *investigate*; take numbers only from untraced runs.
- GPU telemetry: low clocks at **full power** are normal for a laptop GPU at its power limit; only low clocks
  **and** low power draw (e.g. 232 MHz at 7 W) mean a stuck GPU. The check uses both.

## 3. Results

`<Project>/Saved/CoDevKit/Bench/<label>_<YYYYMMDD_HHMMSS>.json`:

```jsonc
{
  "schema": 2,
  "label": "baseline",
  "csv": "D:/.../baseline_20261127_174158.csv",
  "views": ["shadercomplexity", "nanite:Overdraw"],
  "started": "...", "finished": "...",
  "frames_per_shot": 300, "warmup_frames": 180,
  "environment": {
    "project": "...", "map": "...", "engine": "5.8.4-...", "build_config": "Development", "editor": false,
    "gpu": "NVIDIA GeForce RTX 5080 Laptop GPU", "rhi": "D3D12", "cpu": "...", "cpu_cores": 12,
    "resolution": "1920x1080", "screen_percentage": 100,
    "scalability": { "sg.ShadowQuality": 3, ... }
  },
  "shots": {
    "01_HeroStreet": {
      "frames": 300,
      "frame_ms":  { "avg": 8.9, "median": 8.9, "p95": 10.0, "p99": 11.3, "max": 12.1 },
      "game_ms":   { ... }, "render_ms": { ... }, "rhi_ms": { ... }, "gpu_ms": { ... },
      "draw_calls": { ... }, "primitives": { ... },
      "hitches": { "frames_over_16_7ms": 0, "frames_over_33_3ms": 0, "frames_over_50ms": 0, "spikes_over_2x_median": 0 }
    }
  }
}
```

| Metric | Source | Read it as |
|---|---|---|
| `frame_ms` | frame delta | What the player feels |
| `game_ms` | `GGameThreadTime` | Gameplay/actors/tick; high with many ticking actors |
| `render_ms` | `GRenderThreadTime` | Scene management, visibility, command building; high with many primitives |
| `rhi_ms` | `GRHIThreadTime` | Submitting work to the GPU driver |
| `gpu_ms` | `RHIGetGPUFrameCycles` | GPU frame time |
| `draw_calls` | `GNumDrawCallsRHI` | Low with Nanite even when the scene is heavy |
| `primitives` | `GNumPrimitivesDrawnRHI` | Triangles/primitives submitted by the RHI |

Report **medians** for comparisons and **p95** for hitching. The largest of game/render/GPU is the bottleneck.

## Methodology checklist

- [ ] Both runs' `.preflight.json` say `"reliable": true`, and `gpu_telemetry.clock_ratio` is similar.
- [ ] Same machine, same power state/vendor performance mode, same resolution and scalability for both runs.
- [ ] Editor closed; no other heavy apps.
- [ ] Run each side **at least 3 times**, preferably **interleaved** (`-AltLabel`, A,B,A,B…) so machine drift
      cancels — see [Compare.md](Compare.md). Compare with `CompareRuns.ps1`, not by eye.
- [ ] Let the machine warm up (one throwaway run) after a reboot.
- [ ] Only claim changes larger than the noise floor.
- [ ] Keep the JSON and PNGs with the case study.
