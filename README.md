# CoDevKit

**An Unreal Engine 5 plugin for co-development technical artists:** audit a partner studio's level against a
performance budget, fix what's over it safely, prove the result with numbers that survive machine noise, and add
shared material features (weather, ageing) to their existing materials, without rebuilding their art.

Built and tested on five real third-party environments (see [Test environments](#test-environments)): a 76,316-actor
city, a night city full of lights, Blueprint buildings full of decals, painted and procedural foliage, streaming
sublevels.

## What it does

| | |
|---|---|
| **Audit** | 35 budget rules over a level and the assets it uses: actors, primitives, Nanite materials, texture size and memory, material overrides and usage flags, default-grid slots, **lights** (unbaked static lights, shadowed/overlapping lights, draw distances), **decals**, **foliage** (cull, shadows, wind, collision per foliage type), **particles**, legacy actors. Reads the project's renderer settings. HTML / Markdown / JSON, headless in seconds |
| **Fix** | Instancing of repeated meshes (keeps painted foliage, sets the material usage flags it needs), empty-actor cleanup, default-grid material slots, missing usage flags, light mobility + draw distances, baked-lighting leftovers, decal fade, foliage type settings, texture memory fit-to-budget, material overrides → child masters, translucent-on-Nanite. Dry run, backups, exact undo; level fixes copy sublevels too |
| **Benchmark & Compare** | Standalone game through fixed cameras: thread / GPU-pass / memory timings per quality tier. Interleaved A/B runs and a paired significance rule validated with A/A tests; preflight blocks busy or throttled machines |
| **Retrofit** | Injects material functions into existing masters — including Material Attributes and landscape masters: **weather** (wetness, puddles, rain ripples, snow that builds up, a rain mask so sheltered spots stay dry, rain that soaks and dries) and **age** (saturation-aware sun fade, grime, streaks, moss, rust on rough metal, dust, ash). Quality tiers; one controller actor |
| **Pipeline** | The same rules as Unreal **Data Validation** on save, two editor panels (Audit & Fix, Retrofit with live controls), and `RunCI.ps1` with JUnit output for build machines |

![Hero Street benchmark camera](Docs/Report/img/hero.jpg)

## Results

### Abandoned Hong Kong

| | Before | After |
|---|---|---|
| Actors / primitives | 76,316 / 69,129 | **8,355 / 8,670** (repeated props instanced) |
| Render thread, 6 benchmark cameras | 7.9–10.4 ms | **−1.4 % to −24.8 %, better on all six** (interleaved, paired) |
| Texture memory needed in game (street cameras) | 331–541 MB | **−34 % to −44 %** (colour maps kept at 4K) |
| Audit | 4 errors, 5 warnings | **0 errors, 2 warnings**; CI passes (1,002 assets) |
| Visual change from the fixes | — | ≤ 0.04 % of pixels |
| Weather + age retrofit, GPU cost | — | Low / Medium: **none measurable**; High: +0.15–0.5 ms (Lumen reflections) |

![Render thread per camera, before and after instancing](Docs/Report/img/chart_hk_render.png)

![Texture memory per camera, before and after the texture fix](Docs/Report/img/chart_hk_textures.png)

The finding that shaped the weather work: **the cost of wet surfaces is the lighting response, not the shader.**
The weather function itself measures as free; making surfaces glossy pushes them under Lumen's trace threshold.
One global "wet roughness" value controls it: at Epic, gloss 0.08 costs +1.0–1.4 ms, and 0.45 gives 0.9–1.5 ms of
that back.

### Four more levels

![The four test levels](Docs/Report/img/levels_overview.jpg)

| Level | Main problem found | Fix | Measured (interleaved, paired) |
|---|---|---|---|
| CyberPunk City | 123 "static" lights never baked (static lighting off), 119 without draw distance, 56 shadowed | `lights` | GPU **−6.7 % to −23.3 %**, 16 better / 0 worse |
| Abandoned City | 2,737 loose mesh actors; 5 Cascade smoke emitters; grid-material curbs and parapets | `instancing`, `foliage`, `default_materials`, `material_usage` | no significant change (2,906 → 916 actors; all cameras trend faster, not consistently); **smoke = up to 20 ms GPU** (show-flag A/B) |
| Medieval | 591 decals in Blueprints; 43k foliage instances never culled | `foliage` | no significant change at the authors' cameras |
| Tropical Rainforest | 765 of 766 actors in streaming sublevels; 489k foliage instances | `instancing`, `foliage` | no significant change |

![GPU time per camera on CyberPunk City, before and after the lights fix](Docs/Report/img/chart_cp_gpu.png)

The largest cost on Abandoned City wasn't in any static rule: one camera sits next to a Cascade smoke emitter. An
interleaved run with only `ShowFlag.Particles 0` changed proves it — 26.8 → 6.1 ms GPU at that view:

![Smoke on vs off at the same camera](Docs/Report/img/fx_smoke_ab.jpg)

The new levels also broke the tool in four silent ways, now fixed: instancing deleted foliage painted on the
replaced actors, level fixes lost changes made in streaming sublevels, Blueprint dynamic materials crashed the
audit — and instanced meshes whose master lacked the *Used with Instanced Static Meshes* flag rendered the default
grid material in game (the editor sets the flag on the fly, so it only showed in standalone; it had also made the
first Abandoned City benchmark look better than it was, since corrected). The audit now checks usage flags and
default-material slots, and the instancing fix sets the flags it needs:

![Instanced curb before and after the usage-flag fix](Docs/Report/img/fix_default_material.jpg)

Write-up: [Docs/CaseStudies/DemoLevels_LightingDecalsFoliage.md](Docs/CaseStudies/DemoLevels_LightingDecalsFoliage.md).

## Retrofit gallery

The same two functions, injected into each pack's own master materials and driven by one controller actor —
nothing in the partner's art was re-authored. Each grid is one camera in a standalone game; only the controller
values change (`codev.weather` / `codev.age` console commands).

**Abandoned Hong Kong — weather and age on the first test level.**

![Weather and age on Abandoned Hong Kong](Docs/Report/img/retrofit_hk.jpg)

**Rain at night — CyberPunk City.** Wetness darkens and glosses the street, puddles form in low spots, ripples
animate in them, and the neon reflects through Lumen.

![Rain on CyberPunk City](Docs/Report/img/retrofit_rain_cyberpunk.jpg)

**One alley, three weathers — Abandoned City.** Rain, snow that settles on up-facing surfaces first and builds
over the rubble, and wind-blown dust from the age function. (This view first exposed the usage-flag bug above: the
curb stones rendered as the grey grid and took no snow.)

![Weather on Abandoned City](Docs/Report/img/retrofit_weather_abandoned.jpg)

**Ageing — Abandoned City.** Grime where rain doesn't wash plus vertical rain streaks down the plaster; moss creeping
from damp, shaded bases (never on sun-baked faces or metal).

![Age effects on Abandoned City](Docs/Report/img/retrofit_age_abandoned.jpg)

**Snow, rain and dust on the ground — Medieval.** This level's landscape and building masters use Material
Attributes; the retrofit wraps them in a Break → Make adapter, so the ground takes the weather along with the props:
snow fills around the pebbles, rain leaves puddles in the soil. Two masters were deliberately left out: the trunk
master already uses Unreal's limit of two parameter collections (the retrofit needs one), and the vertex-paint
master's specular reads the pixel normal, so it keeps its own normal.

![Weather on Medieval](Docs/Report/img/retrofit_weather_medieval.jpg)

**Every age effect — Abandoned Hong Kong:** sun fade, grime, streaks, moss, rust, dust, ash.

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

## Test environments

CoDevKit was tested on these Fab packs, each bought and used as a stand-in for a partner studio's content. They
are paid assets and are **not included** here; the screenshots are renders made while testing the tool, and every
pack belongs to its creator. Any UE5 level works as a test case.

| Level in this repo | Fab listing | Creator |
|---|---|---|
| Abandoned Hong Kong | [Abandoned Hong-Kong](https://www.fab.com/listings/28efac03-2961-48c6-a385-f72fb52e594c) | Anatolii Umanets |
| Abandoned City | [Post Apocalyptic NYC Environment Megapack](https://www.fab.com/listings/0a5415a6-93c3-4b4c-bd88-44f6a2930f7d) | Leartes Studios |
| Tropical Rainforest | [MW Tropical Rainforest Biome](https://www.fab.com/listings/7745eddf-2b7d-4d47-8d68-e487dd564837) | MAWI United |
| CyberPunk City | [Modular CyberPunk City Asset Pack](https://www.fab.com/listings/c5c3da33-3546-40ff-85c0-dd24a07cd638) | HpdizzoArt |
| Medieval | [Medieval Environment (Mountain, Church, Cemetery)](https://www.fab.com/listings/8c4e8d0c-9a21-4999-88b2-b969c6d12c2a) | FreshCan |

Problems the audit reports in these levels are findings about *how a level is set up for a given budget*, the
everyday work of co-development — not judgements of the packs, which are built for flexibility rather than one
project's target.

## Repository

| Path | |
|---|---|
| `Plugins/CoDevKit/` | The plugin: C++ runtime + editor modules, Python package (`Content/Python/codevkit`), scripts, budgets, retrofit assets |
| `Plugins/CoDevKit/Docs/` | Docs per module: [Benchmark](Plugins/CoDevKit/Docs/Benchmark.md), [Audit](Plugins/CoDevKit/Docs/Audit.md), [Budget](Plugins/CoDevKit/Docs/Budget.md), [Compare](Plugins/CoDevKit/Docs/Compare.md), [Fix](Plugins/CoDevKit/Docs/Fix.md), [Retrofit](Plugins/CoDevKit/Docs/Retrofit.md), [Pipeline](Plugins/CoDevKit/Docs/Pipeline.md), [Architecture](Plugins/CoDevKit/Docs/Architecture.md), [Python API](Plugins/CoDevKit/Docs/PythonAPI.md) |
| `Plugins/CoDevKit/CHANGELOG.md` | Every version, what was verified, and what broke along the way |
| `Plugins/CoDevKitMCP/` | Optional bridge so an AI agent can drive the same APIs in a live editor (Unreal MCP) |
| `Docs/Overview.md` | Why the tool is built this way: runtime vs static analysis, the measurement method, the plan |
| `Docs/CaseStudies/` | The Hong Kong numbers step by step; the four 0.13 levels (lighting, decals, foliage) |
| `Docs/Report/index.html` | One-page visual report (open locally) |

## How it's built

C++ where it has to run in the game, needs engine internals or must be crash-safe (benchmark, instancing, the
weather controller, the validator, the editor panels); Python for rules, fixes, retrofits and reports, the parts a
partner's TA will read and extend. Material functions are generated from code, so they can be reviewed and rebuilt.
