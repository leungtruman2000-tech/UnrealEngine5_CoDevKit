# Changelog

All notable changes to CoDevKit. Versions follow `MAJOR.MINOR.PATCH`; pre-1.0 minors may break APIs.

## [0.15.1] — 2026-11-30 — Panel automation

### Added
- `codev.panel` console command: `audit` / `retrofit` open a tab and run *Audit open level* / *Preview*;
  `select <row>`, `size <w> <h>` and `shot <audit|retrofit> <png>` (saves the tab as Slate drew it). Used for the
  README screenshots; also for demos and automated UI checks.
- README: banner, headline numbers, editor-panel screenshots.

## [0.15.0] — 2026-11-29 — Retrofit on foliage

### Added
- **Foliage mode** in both functions (`Foliage` input, driven by a `CDK_Foliage` scalar parameter the retrofit adds to
  each master — detected default, overridable per instance). On leaves: no puddles/ripples, grime, streaks, moss or
  rust; sun fade becomes **drying** (straw/brown, sun-exposed leaves first); wetness, snow, dust and ash kept.
- **Subsurface colour** pin on both functions, wired on foliage-shaded masters: darkens when wet, whitens under snow,
  dries with the leaf — a snowy leaf no longer glows green when backlit.
- Foliage detection: plant words in the master name, else foliage/subsurface shading with mostly plant-named
  instances (Abandoned City uses foliage shading on tables, lamps and a wire fence — shading alone misfired).

### Fixed
- Snow and dust collected on the underside of two-sided leaves: "up" now uses vertex normal × `TwoSidedSign`.
- **The rain mask ignored foliage canopies.** The capture left out every *actor* more than twice the area (meant for
  sky domes), and a level's Instanced Foliage Actor spans the whole level — so no tree sheltered anything (Rainforest:
  snow under the jungle canopy). It now leaves out oversized *components* only, and never instanced ones; the canopy
  shelters the ground and snow reaches only gaps and leaf tips.

### Verified
- Retrofitted foliage: Abandoned City branches/bushes/grass (`M_Master_BranchWindEffect`, `M_Master_Plant`),
  Rainforest leaves (`MTL_MW_FoliageRain_MASTER`) plus its landscape, rock/trunk and default masters. All 23
  retrofitted masters compile (`GetMaterialCompileErrors`). Medieval's foliage masters are refused by the 2-collection
  limit (their wind uses 2–3).

## [0.14.0] — 2026-11-29 — Retrofit for Material Attributes and landscape masters

### Added
- **Material Attributes masters** (incl. landscape masters) can be retrofitted. CoDevKit inserts a tagged
  Break → Make Material Attributes adapter in front of the MaterialAttributes pin (every attribute passed through)
  and injects into the Make node's inputs exactly as it does into property pins; removing the last feature removes
  the adapter (verified: node count and pin source back to the original on both Medieval masters). Medieval:
  `M_Master_MM_Landscape` (the ground) and `M_Vertex_Paint` (26 building instances) now take weather and age.
- `UCoDevKitEditorLibrary::GetMaterialCompileErrors` — compile a material and return its errors (needs an editor
  with a renderer). Used to verify every retrofitted master: all 16 compile.

### Fixed
- A retrofit could make a master fail to compile — and render the default material in game — when the master's
  colour/specular reads the pixel normal (PixelNormalWS, or a Fresnel inside a layer function): the retrofit's Normal
  output depends on base colour, so Normal would depend on itself (`Invalid node PixelNormalWS used for Normal
  input`, found on Medieval's `M_Vertex_Paint`). Such masters are detected (graph and called functions, recursively);
  the retrofit then reads the normal but leaves the Normal pin as authored (snow/dust don't soften normals there;
  everything else applies).
- A retrofit could push a master over UE's limit of **2 Material Parameter Collections** per material (the retrofit
  uses one): `M_Master_Trunk`'s wind branch already used two, so cedar-trunk instances with wind on failed to compile
  (the master's default permutation compiled, hiding it). `check()` now counts the collections a master references —
  every branch and called function — and skips masters already at two, with the reason. Trunk reverted; every other
  retrofitted master uses at most one other collection. Final Medieval renders: no material warnings in the log.

### Docs
- README: what it does up front, a Hong Kong weather/age grid, test-environment credits with Fab links.

## [0.13.1] — 2026-11-29 — Material correctness in game

### Fixed
- **Instanced meshes rendered the default grid material in game.** The instancing fix created instanced components
  whose masters lacked *Used with Instanced Static Meshes*; the editor sets missing usage flags on the fly, a
  standalone game or cooked build renders the default material. Found in a retrofit screenshot (Abandoned City curbs:
  grey checker, no snow). The instancing fix now sets the flags it needs (backed up, in its report).
- Corrected the 0.13 Abandoned City benchmark, which had compared against that broken copy: with all usage warnings
  gone, 0 better / 0 worse / 20 no significant change (was reported as 7 better).

### Added
- `materials.missing_usage_flags` (error) + `material_usage` fix: masters missing *Used with Instanced Static Meshes*
  or *Used with Nanite* for the geometry they render on in the level.
- `meshes.default_material` (error) + `default_materials` fix: mesh slots showing the engine grid (empty, or
  WorldGridMaterial). Filled only from evidence: a material named like the slot (nearest folder), or a near-identical
  slot name on the same mesh (import typo). Copies whose component overrides the slot don't count.
  Abandoned City: `SM_Road_1` slot `MI_Road_1` → MI_Road_1 (60 copies); `SM_Building_4` slot `ParaphetBuilding` →
  the material of `ParapethBuilding` (9 copies).

## [0.13.0] — 2026-11-29 — Lighting, decals, foliage; four new test levels

Tested on four more third-party levels (Abandoned City, Medieval, CyberPunk City, Tropical Rainforest), each with
problems Hong Kong didn't have.

### Added — audit (`audit/rules_scene.py`, 18 rules)
- **Effects:** legacy Cascade particle systems (`fx.cascade_emitters`) — added after the benchmark found five smoke
  emitters costing up to 20 ms GPU on Abandoned City (`ShowFlag.Particles 0` A/B: −77 % GPU at that camera).
- **Lighting:** Static/Stationary lights in a project without baked lighting (they render as Movable), shadowed local
  lights over budget, overlapping shadowed lights at one spot, missing max draw distance, huge radii, shadowed
  volumetric lights (only when volumetric fog is on). Reads `r.AllowStaticLighting`, Lumen and VSM settings.
- **Decals:** count (Blueprint-owned decals included), projection boxes over 20 m, decals that never fade.
- **Foliage** (per foliage type, C++ `DescribeFoliage`): never culled, small shadow casters, wind (WPO) without a
  disable distance, small types with collision, instance count.
- **Scene:** Lightmass volumes without static lighting, deprecated AtmosphericFog, BSP brushes, reflection captures
  under Lumen; landscapes without a material; several unbound post-process volumes.
- Decal and landscape materials now count as used by the level (textures → memory, graphs → sampling rules);
  landscape masters get their own texture-sample budget (`landscape_max` 24).

### Added — fixes
- `lights` (level): Static/Stationary → Movable when static lighting is disabled (no visual change); Max Draw
  Distance + fade from each light's radius.
- `legacy_lighting` (level): removes baked-lighting-only volumes when static lighting is disabled.
- `decals` (level): Fade Screen Size on decals that never fade.
- `foliage` (asset): end cull distance from screen size (~8 px at 1080p), shadows off and NoCollision on small
  numerous types, WPO disable distance — on the **foliage types** (asset or local), backed up, revertible; the level's
  foliage is refreshed and saved. Same plan as the audit rules.
- All in the panel (Preview / Apply / Undo), `RunFix.ps1` and the CLI.
- `bench.plan_auto_cameras` / `add_cameras`: benchmark shots for a level without any — the authors' cameras if
  there are some, otherwise an aerial and ground-level views from the level bounds.

### Added — retrofit
- `codev.age <age> [sunfade grime streaks moss rust dust ash]` console command (sets every Weather Controller), the
  age counterpart of `codev.weather`, so standalone runs can show or benchmark each age effect.
- Retrofit gallery: weather + age applied to the CyberPunk, Abandoned City and Medieval masters (2 + 6 + 4), shown
  per feature from the same cameras (README, `Docs/Report/img/retrofit_*.jpg`).

### Changed
- **Moss looked like lime paint on bright levels** (Abandoned City): saturated green under high exposure, and the
  "dark = crevice" proxy covered every dark object. Moss is now a low-saturation olive in two tones that keeps some
  surface detail, grows mainly from ledges and the splash band, weighs darkness much less, and never fully covers an
  open vertical wall. `MF_CDK_Age` rebuilt and re-applied on all 14 retrofitted masters (revert → rebuild → apply).

### Fixed
- **Instancing deleted painted foliage.** Foliage instances based on a replaced StaticMeshActor were deleted with
  it (Abandoned City: 272 of 525 instances). They're now re-based onto the instanced component first.
- **Level fixes lost changes in streaming sublevels.** "Save as" of the persistent level only wrote the persistent
  level (Rainforest: 1 actor there, 765 in two sublevels of the pack). A level fix now copies the level *and* its
  sublevels (`<Sub>_CDK`), retargets the copy's streaming levels (C++ `RetargetStreamingLevels`), and saves only
  `_CDK` levels; anything else is reported as not saved.
- Dynamic material instances from Blueprints (flickering lights) crashed the audit (transient objects reloaded by
  path); they now count as their parent asset.
- Saving levels in place (foliage fix and its revert) always backs up every level file first. Found the hard way:
  an earlier revert re-saved the Rainforest pack's `TropicalRainforestBiome_Procedural` sublevel without a backup
  (content unchanged: the types had just been restored).

### Verified (headless, interleaved benchmarks, 3 pairs) — `Docs/CaseStudies/DemoLevels_LightingDecalsFoliage.md`
- CyberPunk `lights`: 16 better / 0 worse; GPU −6.7…−23.3 % (shadow projection 2.0 → 0.55 ms at the aerial view).
- Abandoned City `instancing`+`foliage`: all 525 foliage instances kept. (Benchmark corrected in 0.13.1: 0 / 0 / 20 n.s.)
- Medieval / Rainforest `foliage` (+ instancing): no significant change at the authors' cameras (reported as such).
- Foliage revert restores every type exactly (13 + 4 types).
- Not yet verified in the live editor panel (Preview / Apply / Undo of the new fixes).

### Known limits
- Lights whose Blueprint construction script sets their mobility revert on load (CyberPunk: 3 flicker lights); the
  audit after the fix lists them — change the Blueprint.
- Shadowed-light count/overlap, large decal boxes, BSP and AtmosphericFog are reported, not fixed: they're art calls.

## [0.12.0] — 2026-11-28 — Retrofit in the editor

### Added
- Two tabs under Tools: **CoDevKit Audit & Fix** and **CoDevKit Retrofit** (same widget, two modes). Retrofit tab:
  feature picker (weather / age), Preview, Apply…, Remove…, Add Weather Controller, Undo last change; list of the
  level's masters with status and instance counts. Retrofit apply/remove share the undo history with the fixes.
- Fixed: the Weather Controller (only a scene component) was reported as an empty actor — and the cleanup fix would
  have deleted it. Only plain `Actor` instances now count as empty/grouping leftovers; subclasses never do
  (`audit.collect.is_leftover_candidate`, shared by audit and fix). Hong Kong: grouping count unchanged (862).
- The Retrofit tab embeds the level's Weather Controller settings (Weather / Rain / Rain Mask / Age categories only),
  found automatically and refreshed when the level or controller changes.

### Verified (live editor, Hong Kong _CDK)
- Preview lists both masters as already retrofitted and the translucent child master as skipped (with reason).
- Remove age → weather stays wired to the original graph; Undo → age back underneath weather.
- Add Weather Controller selects the level's existing controller.

## [0.11.0] — 2026-11-28 — Weather & age refinements

### Added / changed
- Rain soaks and dries over time (Wet From Rain, SoakTime, PuddleFillTime, DryTime; RainWetness/RainPuddles readouts).
- Height-aware build-up for snow (weather) and dust/ash (age): crevices → flat ground → steeper faces; thicker cover
  hides detail; shaded rim on dust/ash.
- Rust restricted to rough metal (glass and polished metal stay clean).
- Sun fade weighted by saturation, reds shift pink-white.
- Age noise projected per surface plane + two rotated scales (no stripes); moss grows from wall bottoms/cracks/low spots,
  none on sun-baked faces.
- Feature layer order (`FEATURES[...]["layer"]`): age always below weather.

### Verified on Hong Kong
- Rain: ~6 s of full rain with a 10 s soak time → wetness 0.67, puddles 0.33 in the material parameters.
- Screenshots: snow 0.35 covers flat ground, 0.7 spreads onto bins/barriers/ledges; dust builds similarly; vivid signs
  fade strongly; moss off the sunlit street (it was tinting it green before the fix).
- Cost, weather + age together vs pristine masters: Low / Medium no significant change (30/30 each); High GPU
  +0.15–0.5 ms, mostly Lumen reflections.
- `RunBenchmark.ps1`: a failed preflight is re-checked (`-PreflightRetries` 4 × `-PreflightRetryWait` 30 s) before giving
  up — a chat app's CPU spike had stopped a 40-minute set.

## [0.10.0] — 2026-11-28 — Retrofit feature 2: age

### Added
- `age` retrofit feature (`MF_CDK_Age`): sun fade, grime (sheltered + splash band), streaks, moss, rust (metal only),
  dust/sand (wind-aware), ash; one Age slider; per-instance `CDK_AgeAmount`; Low vs Medium+ tiers; reuses the
  rain-mask capture as sky exposure.
- Weather Controller "Age" section (Age, Sun Fade, Grime, Streaks, Moss, Rust, Dust, Ash, Wind Yaw, sun from level or
  manual); MPC vectors AgeA, AgeB, SunDirection, Wind.
- Retrofit stacks features: a new feature is inserted underneath existing CoDevKit calls (age under weather); revert
  reconnects chains. `RunRetrofit.ps1 -Feature age`.

### Verified on Hong Kong
- Every effect visible on its own slider (editor, Hero Street); feature stacking + revert round-trip checked.
- Cost per tier, interleaved: Low / Medium / High — GPU unchanged on every shot (30/30, 29/30, 30/30 no significant change).

### Tuned during the phase
- Controller looked up the directional light every tick → cached.
- Sun fade first required direct sun-facing and open sky, invisible on signage under balconies → driven by sky
  exposure with a sun-facing boost; moss allowed on damp shaded faces even when sheltered.

## [0.9.0] — 2026-11-28 — Weather v3: rain mask, ripples, quality tiers

### Added
- Weather function v3: Quality Switch tiers (Low = wetness + snow; Medium = + puddles + rain mask; High/Epic = +
  ripples); rain mask (top-down capture, sheltered = dry, normal-offset lookup for walls); Custom HLSL rain ripples.
- Weather Controller: **Rain** (ripples), **Rain Mask** settings (use, size, ignore tag) and **Capture Rain Mask**;
  capture on play / when moved. `codev.weather` 5th argument = rain; refuses to run without a world.
- MPC `Rain` and vector `RainMaskArea`; `RT_CDK_RainMask`; `UCoDevKitEditorLibrary::EnsureCollectionVectorParameter`.

### Fixed during the phase
- Depth-only scene captures don't render Nanite → capture scene colour + depth (alpha).
- UE5 auto ortho planes shift the near plane → disabled for the mask capture.
- `codevkit.bench.pilot` piloted the camera actor, so later viewport moves rotated a benchmark camera (Hero Street was
  saved looking at the sky) → now puts the viewport at the camera's view without piloting; camera restored from the
  original level.
- Rebuild guard read the asset registry, which lags a revert → checks the loaded materials instead.
- Translucent child masters are no longer retrofitted (eligibility), matching the rules.

## [0.8.2] — 2026-11-28 — Fix for translucent materials on Nanite

### Added
- `nanite_translucent` fix (`codevkit.fix_nanite`) with an option: `nanite_off` (keeps the look) or `masked` (keeps
  Nanite); backup, swap manifest, exact revert. Audit rule `meshes.nanite_unsupported_material` now points to it.
- Panel: fixes that are an art call ask which option in the confirmation (Yes / No / Cancel); Preview lists every option.
- `RunFix.ps1 -Option`, `cli.py fix --option`.

### Changed
- Panel Apply that changes nothing reports "nothing to change" and adds no undo step.

### Verified (live editor, Hong Kong _CDK)
- Both options: audit errors 1 → 0; undo restores Nanite / the original parent; nothing left dirty.
- A user's panel instancing run from the original level reproduced the verified copy exactly (8,355 actors, 1,205 components).

## [0.8.1] — 2026-11-27 — Fix from the panel

### Added
- Panel **Preview fix / Apply fix… / Undo last fix** for the selected finding's automatic fix: dry-run plan in the
  list, confirmation dialog, progress dialog, automatic re-audit with before → after counts, persistent undo history.
- `UCoDevKitEditorLibrary::ClearPackageDirtyFlag`.

### Fixed
- Level fixes run in an interactive editor saved the copy but left the fixed content, unsaved, in the original
  level (Ctrl+S would have overwritten the original). The original is now marked clean and the copy is opened.
  Headless runs were never affected.

- Panel: fix buttons looked dead on findings without an automatic fix → new "Automatic fix" column (fix name or
  "manual"), the fix bar always follows the selected row and says when a finding needs a manual fix.

### Verified (live editor, test level with 60 repeated cubes + 2 empty actors)
- Preview → apply (copy opened, 1 actor, audit 1 → 0 errors, nothing dirty) → undo (original reopened, 62 actors).

## [0.8.0] — 2026-11-27 — Pipeline: Data Validation, editor panel, CI

### Added
- `UCoDevKitValidator` (Data Validation): budget rules on textures, static meshes, materials and instances on save,
  Validate Assets, submit and the DataValidation commandlet; errors fail, warnings report.
- `codevkit.validate`: the audit's asset rules per asset (one rule set), budget hot-reload, CI run with JSON,
  Markdown and JUnit XML; `cli.py validate`.
- Editor panel **Tools › CoDevKit** (`SCoDevKitPanel` + `codevkit.panel`): audit open level, validate selection,
  why/fix per row, double-click to the asset, open HTML report.
- `Scripts/RunCI.ps1`: validate + audit levels headless → `codevkit-{validate,audit}.junit.xml`, `summary.md`, exit codes.
- `CoDevKitPython` C++ helper (base64 JSON through `EvaluateStatement`). Plugin now depends on DataValidation.
- Docs: Pipeline.

### Verified on Hong Kong
- Engine Data Validation reports CoDevKit errors/warnings with why + fix (SM_fabric fails, T_Concrete warns,
  MI_Cable_2 passes after the override fix).
- CI: 1,002 assets in 4 s + map audit, 24 s total; fails (exit 1) on the 4 translucent-on-Nanite slots, matching the audit.
- Live editor (via MCP): Tools menu entry registered; saving T_Concrete logs the CoDevKit warning; panel audit runs
  interactively (shader statistics available).

### Fixed during the phase
- World Partition `Landscape` actors (components live in streaming proxies) were reported as empty actors; nav-mesh
  actors likewise → exempt list extended and now shared by the audit and the empty-actor fix.

## [0.7.0] — 2026-11-27 — Fix: textures and material overrides

### Added
- `texture_max_size` fix (`codevkit.fix_textures`): Maximum Texture Size on oversized textures the map uses, mode
  `fit_budget` (cap only until under the memory budget, least-visible channels first) or `all`; clears Never Stream
  on streamable textures; keep patterns for heroes.
- `material_overrides` fix (`codevkit.fix_overrides`): instances with base-property overrides → one child master per
  (parent, overrides) group, reparented with overrides cleared; translucent-on-Nanite groups flagged.
- `codevkit.assets`: shared backup + swap-manifest helper for in-place asset fixes; both fixes revert exactly from
  their report (`RunFix.ps1 -Revert <report.json> -Apply`).
- Budget `fix.texture_max_size` (`mode`, `headroom`, `priority`, `keep_patterns`); audit `auto_fix` ids now point at
  the real fixes.

### Verified on Hong Kong (instanced copy)
- Textures: 33 of 47 4K maps capped, estimate 826 → 450 MB; in game textures needed −34 to −44% on street shots,
  VRAM −3 to −7%, timings unchanged, visual diff ≤ 0.04% px.
- Overrides: 4 instances → 2 child masters; no visual change. Audit now 1 error / 2 warnings (from 4 / 5 originally).

### Fixed during the phase
- Struct override flags aren't listed by `dir()` in Python → read from the audit's explicit field list.

## [0.6.0] — 2026-11-27 — Retrofit: weather

### Added
- `codevkit.retrofit` + `Scripts/RunRetrofit.ps1`: inject a material function into existing masters by property-named
  pins (one tagged call node); eligibility checks with reasons; dry run; `.uasset` backup + swap manifest; `-Revert`;
  JSON + Markdown reports in `Saved/CoDevKit/Retrofit`.
- Weather feature, generated from code: `MF_CDK_Weather` (wetness, puddles, snow; +1 texture sample),
  `MPC_CDK_Weather` (`Wetness`, `Puddles`, `Snow`, `WetRoughness`), `CDK_WeatherAmount` per-instance opt-out.
- `ACoDevKitWeatherController` (runtime C++ actor, live editor preview, Sequencer-interp-able) and `codev.weather`.
- `UCoDevKitEditorLibrary::EnsureCollectionScalarParameter` / `DescribeCollection` (MPC parameter GUIDs can't be set from Python).
- `RunBenchmark.ps1 -AltExtra` (per-side console commands) and `-AltSwap` (alt runs use original asset files, restored after).
- Docs: Retrofit.

### Verified on Hong Kong (interleaved, 3 pairs, paired)
- Weather off vs original: no significant change on any shot → the function itself is effectively free.
- Wet (gloss 0.08) vs original: GPU +1.0–1.4 ms, all in Lumen Reflections (0.7 → 2.2–2.7 ms); base pass unchanged.
- Wet gloss 0.45 vs 0.08: GPU −0.9 to −1.5 ms (Lumen Reflections −51 to −71%) → `WetRoughness` made a global knob.

### Fixed during the phase
- Preflight `Get-Counter` occasionally threw a terminating "negative denominator" error → retried.
- Rebuilding a function in place left stale nodes (duplicate pins) and broke a retrofitted master's links → rebuild
  creates a fresh asset and refuses while used; `inject` refuses duplicate pins. Master restored from backup.

## [0.5.0] — 2026-11-27 — Fix: instancing

### Added
- `UCoDevKitInstancing::InstanceRepeatedMeshes` (C++): eligibility checks with skip reasons, grouping by level / cell /
  mesh / mirroring / reflected per-component properties (24 render + collision properties copied), Nanite-aware component
  type (ISM vs HISM), single transaction, dry run.
- `codevkit.fix` + `Scripts/RunFix.ps1`: dry run by default; apply = load source, fix, save as `<Map>_CDK` (source never
  saved; `-Overwrite`); iterative removal of grouping actors left empty; JSON + Markdown reports in `Saved/CoDevKit/Fix`.
- `Scripts/ImageDiff.ps1`: per-shot pixel diff between benchmark runs (visual-regression check).
- Budget `fix.instancing` section (`cell_size`, `folder`); audit `auto_fix` ids now match fix names (`planned:` for unbuilt).
- Docs: Fix.

### Verified on Hong Kong
- 76,316 → 8,355 actors; audit errors 4 → 2; render thread −1.4% to −24.8% on all 6 shots (interleaved, paired);
  visual diff ≤ 0.04% pixels. Known issue: Hero Street p99 spikes (occlusion-query frames) — documented in Docs/Fix.md.

### Fixed during the phase
- Overwriting an existing copy (duplicate onto existing map fails) → save-as.
- Nested grouping hierarchies left 123 empty actors after one cleanup pass → repeat until none.
- Script failure output trimmed to Python errors (full log in `Saved/Logs`).

## [0.4.0] — 2026-11-27 — Compare

### Added
- `RunBenchmark.ps1 -Repeat N`: run sets (same label, back to back; combines with `-Tiers`).
- `RunBenchmark.ps1 -AltLabel/-AltMap/-AltTier`: **interleaved** A,B,A,B… recording so machine drift cancels.
- Benchmark **CPU preflight** (`-CpuBusyPct`, default 30%) and **CPU telemetry** (processor performance/utility).
- `codevkit.compare` + `Scripts/CompareRuns.ps1`:
  - **Benchmark sets**: per shot, median of run medians for thread timings, frame p99, GPU passes, memory, counts.
    **Paired** analysis for interleaved sets (every pair moves the same way and each pair delta clears the floor);
    **unpaired** otherwise (ranges don't overlap, floor cleared, and no set **drifts** by ≥ half the change —
    else verdict "drift"). Floors: 0.1 ms/1% timings, 0.5 ms/5% p99, 0.1 ms/5% GPU passes, 16 MB/2% memory.
    "insufficient data" below 2 runs per side; unreliable/unverified runs excluded; environment-mismatch and
    not-interleaved warnings; budget pass/fail per shot against the after-set's tier `frame_targets`.
  - Validated on Hong Kong (Docs/Compare.md "Why these rules"): sequential A/A 0 better/0 worse; sequential A/B GPU
    better on all shots, render thread correctly "drift"; interleaved A/A 0/0/30 no change; interleaved A/B 19 better /
    0 worse (GPU −19 to −28%, render thread −2 to −6%).

### Fixed
- Interleave mode parse error (`$Repeat:` read as a drive reference) — all scripts now parse-checked.
- Compare console output encoding (UTF-8) on Windows.
  - **Audits**: rules resolved / new / improved / regressed / unchanged, summary deltas.
  - Reports in JSON, Markdown and HTML under `Saved/CoDevKit/Compare`.
- `Resolve-EnginePython` in `CoDevKitCommon.ps1`.
- Docs: Compare.

## [0.3.0] — 2026-11-27 — Runtime profiling

### Added
- `codev.bench` records a **CSV profiler** capture with `CDK_BEGIN/CDK_END:<Shot>` events and Insights bookmarks
  around each sampling window; `RunBenchmark.ps1` launches with `-csvGpuStats` for **per-pass GPU timings**.
- `codevkit.profile` (stdlib only, run with the engine's bundled Python): per-shot GPU passes (median, p95, share),
  memory (GPU local, texture memory required by the view, cached-but-unneeded mips, render-target pool, shader,
  Nanite), PSO misses → `<run>.profile.json` + console summary.
- Frame-stability stats: `p99` per metric and per-shot `hitches` (frames over 16.7/33.3/50 ms, spikes > 2× median).
- **Debug view captures** after sampling: view modes and Nanite visualizations (`nanite:Overdraw`,
  `nanite:RasterMode`, …) — `-Views`.
- **Scalability tiers**: `-Tier` (default Epic, always applied) and `-Tiers Epic,High,Low` (one run per tier).
- `-Trace`: Unreal Insights trace (`cpu,gpu,frame,bookmark`) alongside the results.
- Benchmark JSON schema 2 (`csv`, `views`, `p99`, `hitches`, `gpu_csv_stats`, `sg.ResolutionQuality`).

### Fixed
- Tier leak: `scalability` persists to `GameUserSettings.ini`, so runs without a tier inherited the previous run's
  (a "default" run silently ran at Low). Tiers are now always applied, and the file is backed up/restored around
  every run so editor/PIE settings are untouched.
- GPU telemetry false positive: low clocks at full power draw (laptop GPU at its power limit) were flagged; a run is
  now flagged only for low clocks **and** low power. Uses `enforced.power.limit` (reported by laptop drivers).
- View modes in game need a cheat manager and must go through the player controller (`GEngine->Exec` doesn't reach
  the viewport client); view lists use `+` because `-ExecCmds` splits on commas.
- Crash when the finishing phase read the shot list past its end.

## [0.2.0] — 2026-11-27

### Added
- **Budget files**: `Budgets/Default.json` (schema 1: scope, frame targets, 15 rules with thresholds, severity and
  a `why`) merged with `<Project>/Config/CoDevKit/Budget.json` and an optional extra file (`codevkit.budget`).
- **Audit** (`codevkit.audit`): one collection pass over the level and the meshes/materials/textures it uses,
  then pure-Python rules → findings with severity, counts, items, why, fix, and the Fix operation that can resolve
  them. Rules: repeated mesh actors, empty actors, grouping actors, primitive count, actor count, Nanite
  programmable raster, Nanite unsupported materials, non-Nanite high-poly, material instruction counts
  (interactive only), texture samples, MI base-property overrides, texture max size (with estimated saving),
  non-streaming, non-power-of-two, texture memory total.
- Reports: JSON (with raw collected data), Markdown and a self-contained HTML page (light/dark).
- Headless runs: `codevkit/cli.py` + `Scripts/RunAudit.ps1` (commandlet, exit codes for CI, `-Open`).
- `UCoDevKitEditorLibrary::DescribeMaterial` (compile-free material inspection in C++) and `IsInteractiveEditor`.
- `Scripts/CoDevKitCommon.ps1` shared engine resolution.
- Docs: Audit, Budget; Architecture section on headless execution.

### Verified
- On Abandoned Hong Kong the audit reproduces the manual Day 1 review in ~6 s and corrects it in two places:
  the 7,174 "empty" actors are grouping parents with children (not deletable as-is), and the 46 "non-streaming"
  textures were UI/plugin/render-target textures not used by the level. It also found 3 Nanite meshes with
  translucent instance overrides that the manual review missed (matching the engine's own log warnings).

## [0.1.0] — 2026-11-27

First structured release, extracted from the Abandoned Hong Kong case-study prototypes.

### Added
- `CoDevKit` runtime module with the `codev.bench` camera benchmark (formerly the project-level `bench.run`):
  tagged cameras, warmup + sampled frames per shot, avg/median/p95/max for frame/game/render/RHI/GPU ms,
  draw calls and primitives, per-shot PNG, JSON with `schema` version and full environment description
  (engine, build config, GPU/CPU, RHI, resolution, screen percentage, scalability groups).
- Shared `CoDevKit::FFrameSample` / `SummariseSamples` used by both the benchmark and editor capture.
- `CoDevKitEditor` module with `UCoDevKitEditorLibrary` (Blueprint/Python): editor frame capture,
  background-throttle control.
- `codevkit` Python package: `bench` (camera helpers: find/add/pilot/screenshot), `textures` (`ListTextures` parser).
- `Scripts/RunBenchmark.ps1`: project-agnostic runner; resolves the engine from `EngineAssociation`, refuses to run
  with an editor open, prints a median table.
- Benchmark **preflight**: blocks runs on battery or while another process uses the GPU (per-process GPU
  counters; blocks at `-GpuBusyPct` 10%, records 2–10% users as `notes`; Windows system processes ignored,
  `-IgnoreProcesses` for more); `-Force` overrides.
- Benchmark **GPU telemetry** (NVIDIA): samples clock/power/load during the run and flags runs where the busy
  GPU sat under 40% of its max clock. Outcome of both checks goes in a `.preflight.json` sidecar (`reliable`, `problems`, `gpu_telemetry`).
- Optional `CoDevKitMCP` plugin: `UCoDevKitToolset` for Unreal MCP (RunPython, ExecConsoleCommand, frame capture,
  background throttle).
- Docs: README, Architecture, Benchmark (incl. measured noise floor and methodology), Python API.

### Verified
- Plugin benchmark reproduces the pre-plugin baseline on Abandoned Hong Kong: identical draw calls/primitives,
  frame-time medians within the run-to-run spread (no systematic shift).

### Changed
- Benchmark output moved from `Saved/Bench` to `Saved/CoDevKit/Bench`; console command renamed `bench.run` → `codev.bench`.

### Fixed
- Benchmark screenshots were taken one shot late (after the camera switch) and the last shot was missing;
  screenshots are now taken 10 frames before sampling starts.
