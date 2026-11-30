<h1 align="center">CoDevKit</h1>

<p align="center"><b>An Unreal Engine 5 toolkit for co-development technical artists.</b><br>
Take a partner studio's level, find what's over budget, fix it safely, prove the gain with measurements — and add
weather and ageing to their existing materials without re-authoring their art.</p>

<p align="center">
<img alt="Unreal Engine 5.8" src="https://img.shields.io/badge/Unreal%20Engine-5.8-313131?logo=unrealengine&logoColor=white">
<img alt="C++ and Python" src="https://img.shields.io/badge/C%2B%2B%20%2B%20Python-editor%20plugin-2a78d6">
<img alt="Version 0.15" src="https://img.shields.io/badge/version-0.15-1baf7a">
<img alt="Tested on 5 Fab environments" src="https://img.shields.io/badge/tested%20on-5%20Fab%20environments-eb6834">
</p>

![Weather and age retrofitted onto three third-party levels](Docs/Report/img/banner.jpg)

<p align="center">
<b>−25 %</b> render thread &nbsp;·&nbsp; <b>−44 %</b> texture memory &nbsp;·&nbsp; <b>−23 %</b> GPU &nbsp;·&nbsp; <b>76,316 → 8,355</b> actors<br>
35 audit rules &nbsp;·&nbsp; 11 automatic fixes, all undoable &nbsp;·&nbsp; weather + age on any master — props, landscape, foliage
</p>

**Why it's built this way**

- **Safe** — every fix has a dry run, writes to a copy of the level (sublevels included) or backs up the assets it
  touches, and undoes exactly. The partner's originals are never overwritten.
- **Proven** — results come from standalone benchmarks, original and fixed copy interleaved, with a paired
  significance rule checked against A/A runs. "No significant change" gets reported too.
- **Real content** — built against five paid Fab environments, not a test scene. Each one broke the tool somewhere
  (foliage deleted by instancing, sublevels not saved, grid materials in game); every failure became a check.

## What it does

| | |
|---|---|
| 🔍 **Audit** | 35 budget rules over a level and everything it uses — instancing, textures, Nanite, material permutations and usage flags, **lights**, **decals**, **foliage**, **particles**, legacy actors. Reads the project's renderer settings (Lumen, VSM, static lighting). Headless in seconds; HTML / Markdown / JSON. [Docs](Plugins/CoDevKit/Docs/Audit.md) |
| 🛠️ **Fix** | 11 automatic fixes — instancing, texture memory fit-to-budget, light draw distances, foliage cull/shadow/wind, child masters, material usage flags, default-grid slots and more. Preview → Apply → Undo. [Docs](Plugins/CoDevKit/Docs/Fix.md) |
| 📊 **Benchmark & Compare** | Fixed cameras in a standalone game: thread, GPU-pass and memory timings per quality tier; interleaved A/B runs; machine preflight. [Docs](Plugins/CoDevKit/Docs/Benchmark.md) |
| 🌧️ **Retrofit** | Injects **weather** (wetness, puddles, ripples, snow, rain mask) and **age** (sun fade, grime, streaks, moss, rust, dust, ash; drying on foliage) into a partner's existing masters, driven by one controller actor. [Docs](Plugins/CoDevKit/Docs/Retrofit.md) |
| ⚙️ **Pipeline** | The same rules as Unreal **Data Validation** on save, two editor panels, and `RunCI.ps1` with JUnit output for build machines. [Docs](Plugins/CoDevKit/Docs/Pipeline.md) |

### In the editor

**Tools › CoDevKit Audit & Fix** — audit the open level; each finding says why it matters and how to fix it;
findings with an automatic fix get Preview / Apply / Undo.

![CoDevKit Audit & Fix panel](Docs/Report/img/panel_audit.jpg)

**Tools › CoDevKit Retrofit** — preview which masters can take weather or age, apply or remove them, and drive the
level's Weather Controller in place.

![CoDevKit Retrofit panel](Docs/Report/img/panel_retrofit.jpg)

### Audit & Fix in detail

| Area | What the audit checks | Automatic fix |
|---|---|---|
| **Level** | Meshes placed as many separate actors, empty and grouping actors, actor and primitive counts | `instancing` — repeated actors → instanced components (keeps painted foliage, sets material usage flags); `empty_actors` |
| **Meshes** | Translucent materials on Nanite, Nanite meshes forced onto the programmable rasteriser (WPO, masked), dense meshes without Nanite or LODs, slots showing the default grid material | `nanite_translucent` — Nanite off, or a masked variant; `default_materials` — fills slots from the material named like the slot |
| **Materials** | Shader instruction counts, texture samples, instance overrides that create extra permutations, missing usage flags (instancing, Nanite) | `material_overrides` — sanctioned child masters; `material_usage` — sets the flags |
| **Textures** | Over the size cap, can't stream (Never Stream, no mips, non-power-of-two), total memory against the budget | `texture_max_size` — fits memory to budget, least-visible maps (roughness, masks, normals) first |
| **Lights** | Static/Stationary lights never baked (static lighting off), shadowed local lights over budget, overlapping shadowed lights, no draw distance, huge radii, shadowed volumetric lights | `lights` — Movable mobility, draw distance + fade from each light's radius |
| **Decals** | Decal count (incl. inside Blueprints), projection boxes over 20 m, decals that never fade | `decals` — fade screen size |
| **Foliage** | Types never culled, small types casting shadows, wind with no cut-off distance, collision on small plants, instance count | `foliage` — cull distance from screen size, shadows / collision off on small types, wind cut-off; on the foliage types |
| **Effects** | Legacy Cascade particle systems | — measured instead: show-flag A/B benchmark |
| **Scene** | Baked-lighting volumes without static lighting, deprecated AtmosphericFog, BSP, reflection captures under Lumen, landscapes without a material, competing unbound post-process volumes | `legacy_lighting` — removes the baked-lighting volumes |

Every fix: dry-run preview, applied to a copy of the level (sublevels included) or with backups of the assets it
changes, exact undo, a JSON + Markdown report, and a re-audit. Thresholds live in one budget file per project.

### Retrofit in detail

| Feature | Effect | What it does | Low tier | Medium+ | On foliage |
|---|---|---|---|---|---|
| **Weather** | Wetness | Darkens porous surfaces, glosses everything (one global wet roughness controls the Lumen cost) | ✓ | ✓ | ✓ darker, glossier leaves |
| | Puddles | Pool on flat, up-facing ground; mirror-smooth | — | ✓ | — |
| | Rain ripples | Animated rings in puddles while it rains | — | High / Epic | — |
| | Snow | Fills crevices first, then builds over high points; flattens detail underneath | ✓ | ✓ | ✓ on top of leaves, never undersides |
| | Rain mask | Top-down capture: sheltered spots stay dry and snow-free (roofs, awnings, tree canopies) | — | ✓ | ✓ canopies shelter the ground |
| | Soak & dry | Wetness rises while it rains and dries afterwards (puddles last longer) | ✓ | ✓ | ✓ |
| **Age** | Sun fade | Bleaches sun-exposed faces, saturated pigments first (reds go pink-white) | ✓ | ✓ | becomes **drying**: straw / brown |
| | Grime | Dirt where rain doesn't wash, plus a splash band along wall bottoms | splash band | + sheltered | — |
| | Streaks | Vertical rain stains down walls | — | ✓ | — |
| | Moss | Olive growth from damp, shaded ledges and wall bottoms | — | ✓ | — |
| | Rust | Rough metal only (glass and polished metal stay clean), heavier when sheltered | flat | + breakup | — |
| | Dust / Ash | Settle on up-facing surfaces, piling on the side away from the wind | ✓ | ✓ | ✓ |

Driven by one **Weather Controller** actor (sliders in the Retrofit panel, `Age` drives the age effects together)
or the `codev.weather` / `codev.age` console commands. Works on property-pin, **Material Attributes**, **landscape**
and **foliage** masters; each master gets one tagged function call, removable exactly. Skipped with the reason:
translucent and unlit masters, and masters already at Unreal's limit of two parameter collections. Instances can
opt out (`CDK_WeatherAmount`, `CDK_AgeAmount`) or switch foliage rules (`CDK_Foliage`). Measured cost: none on
Low / Medium; +0.15–0.5 ms on High from Lumen reflections on wet surfaces.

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

**Snow, rain and dust on the ground — Medieval.** This level's landscape and building masters use Material
Attributes; the retrofit wraps them in a Break → Make adapter, so the ground takes the weather along with the props:
snow fills around the pebbles, rain leaves puddles in the soil. Two masters were deliberately left out: the trunk
master already uses Unreal's limit of two parameter collections (the retrofit needs one), and the vertex-paint
master's specular reads the pixel normal, so it keeps its own normal.

![Weather on Medieval](Docs/Report/img/retrofit_weather_medieval.jpg)

**Foliage — Abandoned City (top) and Tropical Rainforest (bottom).** On plant masters the same two functions switch to
foliage rules: snow settles on top of the leaves (never their undersides), the light through the leaf whitens with
it, and age turns into drying instead of grime and moss. The jungle canopy shelters what's beneath it from snow.

![Snow and drying on foliage](Docs/Report/img/retrofit_foliage.jpg)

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
