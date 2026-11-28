# CoDevKit

**An Unreal Engine 5 plugin for co-development technical artists:** audit a partner studio's level against a
performance budget, fix what's over it safely, prove the result with numbers that survive machine noise, and add
shared material features (weather, ageing) to their existing materials, without rebuilding their art.

Built and tested on a real third-party environment: *Abandoned Hong Kong* (Fab, 76,316 actors).

![Hero Street benchmark camera](Docs/Report/img/hero.jpg)

## Results on Abandoned Hong Kong

| | Before | After |
|---|---|---|
| Actors / primitives | 76,316 / 69,129 | **8,355 / 8,670** (repeated props instanced) |
| Render thread, 6 benchmark cameras | 7.9–10.4 ms | **−1.4 % to −24.8 %, better on all six** (interleaved, paired) |
| Texture memory needed in game (street cameras) | 331–541 MB | **−34 % to −44 %** (colour maps kept at 4K) |
| Audit | 4 errors, 5 warnings | **0 errors, 2 warnings**; CI passes (1,002 assets) |
| Visual change from the fixes | — | ≤ 0.04 % of pixels |
| Weather + age retrofit, GPU cost | — | Low / Medium: **none measurable**; High: +0.15–0.5 ms (Lumen reflections) |

The finding that shaped the weather work: **the cost of wet surfaces is the lighting response, not the shader.**
The weather function itself measures as free; making surfaces glossy pushes them under Lumen's trace threshold.
One global "wet roughness" value controls it: at Epic, gloss 0.08 costs +1.0–1.4 ms, and 0.45 gives 0.9–1.5 ms of
that back.

## What it does

| | |
|---|---|
| **Audit** | 15 budget rules over a level and the assets it uses (actors, primitives, Nanite materials, texture size and memory, material overrides…): HTML / Markdown / JSON, headless in seconds |
| **Fix** | Instancing of repeated meshes, empty-actor cleanup, texture memory fit-to-budget (least-visible maps first), material overrides → child masters, translucent-on-Nanite. Dry run, backups, exact undo |
| **Benchmark & Compare** | Standalone game through fixed cameras: thread / GPU-pass / memory timings per quality tier. Interleaved A/B runs and a paired significance rule validated with A/A tests; preflight blocks busy or throttled machines |
| **Retrofit** | Injects material functions into existing masters: **weather** (wetness, puddles, rain ripples, snow that builds up, a rain mask so sheltered spots stay dry, rain that soaks and dries) and **age** (saturation-aware sun fade, grime, streaks, moss, rust on rough metal, dust, ash). Quality tiers; one controller actor |
| **Pipeline** | The same rules as Unreal **Data Validation** on save, two editor panels (Audit & Fix, Retrofit with live controls), and `RunCI.ps1` with JUnit output for build machines |

![Weather and age effects on Hero Street](Docs/Report/img/age_effects.jpg)

## Try it

This is a **plugin-only repository**: it holds the two plugins and their docs, not a game project. Drop the plugin
into any Unreal Engine 5 C++ project (a Blueprint project works once it has one C++ class so plugins can build).

Requirements: Unreal Engine 5.8 (developed on 5.8), Visual Studio 2022/2026 with the Unreal workload, Windows for the
scripts. Python Editor Script Plugin, Editor Scripting Utilities and Data Validation are enabled as dependencies.

1. Copy `Plugins/CoDevKit` (and optionally `Plugins/CoDevKitMCP`) into your project's `Plugins/` folder, enable it in
   the `.uproject` or Edit › Plugins, and build the editor target.
2. Open a level, then **Tools › CoDevKit Audit & Fix** → *Audit open level*. Select a finding with an automatic fix →
   *Preview fix* → *Apply fix…*.
3. **Tools › CoDevKit Retrofit** → pick *weather* or *age* → *Preview* → *Apply…* → *Add Weather Controller*, then
   drag the sliders in the same tab.
4. Headless / CI:
   ```powershell
   Plugins\CoDevKit\Scripts\RunAudit.ps1     -Project Game.uproject -Map /Game/Maps/City
   Plugins\CoDevKit\Scripts\RunBenchmark.ps1 -Project Game.uproject -Map /Game/Maps/City -Label base -AltMap /Game/Maps/City_CDK -AltLabel fixed -Repeat 3
   Plugins\CoDevKit\Scripts\CompareRuns.ps1  -Project Game.uproject -Before base -After fixed
   Plugins\CoDevKit\Scripts\RunCI.ps1        -Project Game.uproject -Maps /Game/Maps/City
   ```

The Hong Kong environment is a paid Fab asset and isn't included; the screenshots are renders of it made while testing
the tool. Any UE5 level works as a test case.

## Repository

| Path | |
|---|---|
| `Plugins/CoDevKit/` | The plugin: C++ runtime + editor modules, Python package (`Content/Python/codevkit`), scripts, budgets, retrofit assets |
| `Plugins/CoDevKit/Docs/` | Docs per module: [Benchmark](Plugins/CoDevKit/Docs/Benchmark.md), [Audit](Plugins/CoDevKit/Docs/Audit.md), [Budget](Plugins/CoDevKit/Docs/Budget.md), [Compare](Plugins/CoDevKit/Docs/Compare.md), [Fix](Plugins/CoDevKit/Docs/Fix.md), [Retrofit](Plugins/CoDevKit/Docs/Retrofit.md), [Pipeline](Plugins/CoDevKit/Docs/Pipeline.md), [Architecture](Plugins/CoDevKit/Docs/Architecture.md), [Python API](Plugins/CoDevKit/Docs/PythonAPI.md) |
| `Plugins/CoDevKit/CHANGELOG.md` | Every version, what was verified, and what broke along the way |
| `Plugins/CoDevKitMCP/` | Optional bridge so an AI agent can drive the same APIs in a live editor (Unreal MCP) |
| `Docs/Overview.md` | Why the tool is built this way: runtime vs static analysis, the measurement method, the plan |
| `Docs/CaseStudies/` | The Hong Kong numbers, step by step |
| `Docs/Report/index.html` | One-page visual report (open locally) |

## How it's built

C++ where it has to run in the game, needs engine internals or must be crash-safe (benchmark, instancing, the
weather controller, the validator, the editor panels); Python for rules, fixes, retrofits and reports, the parts a
partner's TA will read and extend. Material functions are generated from code, so they can be reviewed and rebuilt.
