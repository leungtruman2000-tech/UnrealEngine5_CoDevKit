# CoDevKit

A drop-in Unreal Engine plugin for **co-development technical artists**: the toolkit you bring to a
partner's project to find out what it costs, fix it safely, prove the result, and add shared features
without rebuilding their content.

```
 Audit  ──►  Fix  ──►  Benchmark  ──►  Retrofit
 what's      safe,       before/after     inject shared
 over        undoable    numbers you      material features
 budget      batch fixes can trust        into their masters
```

> **Status: 0.8.0 (early).** Benchmark (with runtime GPU/memory profiling and quality tiers), Audit, Compare, Fix
> (instancing, textures, material overrides), the weather Retrofit and pipeline integration (Data Validation, editor
> panel, CI) work and are proven on real content — see [Roadmap](#roadmap).

## Why

A co-dev studio inherits a new project every few months: someone else's content, naming,
masters and habits. The first week is always the same questions — *where does the frame go,
what breaks the budget, what can we change without breaking their art?* CoDevKit turns that week
into a repeatable pipeline: a budget file, an automated audit, one-click fixes with dry-run and
undo, and a benchmark that gives the same answer twice.

## Features

| Module | What it does | Status |
|---|---|---|
| **Benchmark** | Standalone `-game` run through fixed cameras; per-shot frame/game/render/RHI/GPU ms, draw calls, primitives (avg/median/p95/max); screenshots; JSON results; preflight + GPU-clock telemetry flag unreliable runs | ✅ 0.1 |
| **Runtime profiling** | Per-shot GPU time per render pass (CSV profiler), VRAM/texture/render-target memory, PSO hitches, p99 and spike counts; debug-view screenshots incl. Nanite overdraw/raster mode; scalability tiers (Epic/High/Low as platform proxies); optional Insights traces | ✅ 0.3 |
| **Editor profiling** | In-editor frame capture and background-throttle control, callable from Blueprint/Python | ✅ 0.1 |
| **Budget** | Per-project JSON budget merged over plugin defaults; thresholds, severities and the "why" for each rule | ✅ 0.2 |
| **Audit** | Check a level and the assets it uses against the budget → HTML/Markdown/JSON report; 15 rules (instancing, empty/grouping actors, primitives, Nanite material issues, material overrides/cost, texture size/streaming/memory); headless for CI | ✅ 0.2 |
| **Compare** | Benchmark run sets (≥3 runs/side) → per-shot deltas for timings, GPU passes, memory with a non-overlapping-range significance rule; budget pass/fail per tier; audit-to-audit rule diffs | ✅ 0.4 |
| **Fix** | Dry run → apply (map copy, or in-place assets with backup + exact revert) → verify (audit diff, interleaved benchmark, image diff). Instancing of repeated meshes (Nanite-aware), empty/grouping-actor cleanup, texture memory fit-to-budget, material-instance overrides → child masters | ✅ 0.5 / 0.7 |
| **Retrofit** | Insert shared material functions into existing masters (dry run, backup, revert, features stack). **Weather**: wetness, puddles, snow, rain ripples, rain mask (sheltered = dry). **Age**: sun fade, grime, streaks, moss, rust, dust, ash, one Age slider. Quality tiers; one controller actor; measured per tier via `-AltSwap` | ✅ 0.6 / 0.9 / 0.10 |
| **Pipeline** | Budget rules as Unreal **Data Validation** (on save / Validate Assets / submit); **Tools › CoDevKit** panel (audit open level, validate selection, jump to asset); `RunCI.ps1` for build machines (JUnit XML, exit codes) — one rule set everywhere | ✅ 0.8 |
| **Agent bridge** | Optional [CoDevKitMCP](../CoDevKitMCP/README.md) plugin exposes the kit to AI agents via Unreal MCP (UE 5.8+) | ✅ 0.1 |

## Requirements

- Unreal Engine 5.x (developed on 5.8). The core plugin uses no experimental engine plugins.
- **Python Editor Script Plugin** and **Editor Scripting Utilities** (enabled automatically as dependencies).
- A C++ toolchain to build the plugin (Visual Studio 2022/2026 with the Unreal workload).
- Windows for `Scripts/*.ps1` (the plugin itself is platform-neutral).

## Install

1. Copy `CoDevKit/` into `<Project>/Plugins/`.
2. Enable it in the `.uproject` (or **Edit → Plugins → Technical Art → CoDevKit**):
   ```json
   { "Name": "CoDevKit", "Enabled": true }
   ```
3. Build the project's editor target (or open the project and let Unreal build it).

Blueprint-only projects: add any C++ class once (or a dummy module) so the project can build plugins.

## Quick start — benchmark a level

1. **Place benchmark cameras** in the level. Any camera actor with an actor tag `Bench:<ShotName>` is a shot.
   From the editor Python console:
   ```python
   import unreal, codevkit
   codevkit.bench.add_camera("01_Street", unreal.Vector(1000, 0, 170), unreal.Rotator(0, 0, 0))
   ```
   Save the level.
2. **Close the editor** and run:
   ```powershell
   Plugins\CoDevKit\Scripts\RunBenchmark.ps1 -Project D:\Proj\Game.uproject -Map /Game/Maps/City -Label baseline
   ```
3. Results: `<Project>/Saved/CoDevKit/Bench/baseline_<timestamp>.json` plus one PNG per shot,
   a CSV profiler capture and its per-shot analysis (`.profile.json`), and in the console a median table
   plus the top GPU passes and memory per shot.

   Quality tiers and debug views:
   ```powershell
   ...\RunBenchmark.ps1 -Project ... -Map ... -Label profile -Tiers Epic,High,Low -Views "nanite:Overdraw,nanite:RasterMode"
   ```

Full details: [Docs/Benchmark.md](Docs/Benchmark.md).

## Quick start — audit a level

```powershell
Plugins\CoDevKit\Scripts\RunAudit.ps1 -Project D:\Proj\Game.uproject -Map /Game/Maps/City -Label baseline -Open
```

No editor window needed; opens the HTML report when done. Tune thresholds in
`<Project>/Config/CoDevKit/Budget.json` ([Docs/Budget.md](Docs/Budget.md)). From the editor:
`import codevkit; codevkit.audit.run()`. Full details: [Docs/Audit.md](Docs/Audit.md).

## Quick start — retrofit weather

```powershell
Plugins\CoDevKit\Scripts\RunRetrofit.ps1 -Project D:\Proj\Game.uproject -Map /Game/Maps/City          # dry run
Plugins\CoDevKit\Scripts\RunRetrofit.ps1 -Project D:\Proj\Game.uproject -Material /Game/M_Master -Apply
```

Then place a **CoDevKit Weather Controller** in the level (or type `codev.weather 1 0.6 0` in the console).
Undo with `-Revert`. Full details: [Docs/Retrofit.md](Docs/Retrofit.md).

## Documentation

| Doc | Contents |
|---|---|
| [Docs/Architecture.md](Docs/Architecture.md) | Plugin layout, modules, C++ vs Python split, design rules |
| [Docs/Benchmark.md](Docs/Benchmark.md) | Benchmark cameras, `codev.bench`, `RunBenchmark.ps1`, JSON schema, methodology |
| [Docs/Audit.md](Docs/Audit.md) | Running audits, reports, every rule, known limits, adding rules |
| [Docs/Budget.md](Docs/Budget.md) | Budget files: defaults, project overrides, keys |
| [Docs/Compare.md](Docs/Compare.md) | Run sets, the significance rule, budget check, audit diffs |
| [Docs/Fix.md](Docs/Fix.md) | Fixes, eligibility, grouping, verifying a fix, Hong Kong results and known issue |
| [Docs/Pipeline.md](Docs/Pipeline.md) | Data Validation on save, the editor panel, CI (`RunCI.ps1`, JUnit) |
| [Docs/Retrofit.md](Docs/Retrofit.md) | Material-function injection, the weather function, backup/revert, measuring the cost |
| [Docs/PythonAPI.md](Docs/PythonAPI.md) | `codevkit` Python package and `unreal.CoDevKitEditorLibrary` |
| [CHANGELOG.md](CHANGELOG.md) | Version history |
| [../CoDevKitMCP/README.md](../CoDevKitMCP/README.md) | Optional AI-agent bridge (Unreal MCP) |

## Roadmap

1. ~~**Budget file + Audit**~~ — done in 0.2.
2. ~~**Runtime profiling**~~ — done in 0.3.
3. ~~**Compare**~~ — done in 0.4.
4. ~~**Fix**~~ — instancing and cleanup (0.5), textures and child masters (0.7).
5. ~~**Retrofit**~~ — weather done in 0.6; next: Material Attributes masters, quality-tier variants.
6. ~~**Pipeline integration**~~ — Data Validation, artist panel, CI mode (0.8).
7. **Cooked-build benchmark** — packaged Development/Test runs.
8. **Agent workflows** — documented MCP workflows and a Claude skill on top of the same APIs.

Why this order, and how static analysis and runtime measurement fit together: see the project overview
(`Docs/Overview.md` in the host project).

## Case studies

Results of running CoDevKit on third-party environments live in the host project's
`Docs/CaseStudies/` (first: *Abandoned Hong Kong*, 76k actors, render-thread bound).
