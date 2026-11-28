# Performance Budget — Abandoned Hong Kong slice

Co-dev handover budget for the environment. Targets are what the **environment alone** may cost,
leaving headroom for gameplay, characters, VFX, UI and audio that a shipping game adds on top.

Measured with CoDevKit's `Plugins/CoDevKit/Scripts/RunBenchmark.ps1` (standalone `-game`, no editor, 6 fixed `Bench:` cameras,
180 warmup + 300 sampled frames each, median reported). Reference machine:
RTX 5080 Laptop GPU, Ryzen AI 9 365, 1920×1080, 100% screen percentage, Epic scalability, plugged in.
Run-to-run noise: ±0.2 ms (~2%) across 3 baseline runs.

## Frame targets (environment share)

| Tier | Platform proxy | Target FPS | Frame | Env. render thread | Env. game thread | Env. GPU |
|---|---|---|---|---|---|---|
| Epic | High-end PC | 60 (120 Hz headroom) | 16.6 ms | **≤ 5.0 ms** | ≤ 1.5 ms | ≤ 7.0 ms @1080p |
| High | PS5 / Xbox Series X performance mode | 60 | 16.6 ms | ≤ 5.0 ms | ≤ 1.5 ms | ≤ 8.0 ms (TSR 1440p→4K) |
| Low | Switch 2 / Series S | 30 | 33.3 ms | ≤ 8.0 ms | ≤ 3.0 ms | ≤ 14 ms (reduced Lumen/shadows) |

Console and Switch 2 tiers are budgets, not measurements — they're validated on PC with the
matching scalability settings as a proxy and would be confirmed on devkits in production.

## Content rules

| Area | Rule | Why |
|---|---|---|
| Actors | Repeated props (> 50 copies of one mesh) must be instanced (ISM/HISM or Packed Level Actor), not individual actors | Every actor/primitive costs render-thread scene management, GC, streaming and editor time |
| Actors | ≤ 10,000 primitives per streaming cell | Keeps render-thread visibility and scene updates bounded |
| Geometry | Nanite on for opaque architectural/prop meshes; no WPO/vertex texture sampling on Nanite meshes unless justified | WPO forces Nanite into slower programmable raster and disables some caching |
| Materials | One opaque master per surface family; ≤ 250 PS instructions, ≤ 6 texture samples | Retrofitting (weather) adds cost — the master must start with headroom |
| Materials | Instance overrides of blend mode / two-sided only via sanctioned child masters | Each override silently compiles a new shader permutation |
| Textures | 4K only for hero surfaces seen up close; 2K default; ≤ 512 MB streaming pool for the slice on console | Memory is the hard limit on console and Switch 2 |
| Textures | All world textures must stream (power-of-two, mips) | Non-streaming textures are always fully resident |

## The fix: instancing (CoDevKit 0.5)

`RunFix.ps1 -Fix instancing -Apply` → `Demo_scene_Abandoned_Hong-Kong_CDK` (original untouched), 15 s headless.

| | Original | Fixed |
|---|---|---|
| Actors | 76,316 | **8,355** |
| Primitive components | 69,129 | **8,670** (1,205 Nanite ISMs hold 61,664 instances) |
| Audit errors / warnings | 4 / 5 | **2 / 3** (repeated meshes, primitive count, actor count resolved) |
| Map file | 113.7 MB | 22.2 MB |

Interleaved benchmark (3 pairs, Epic, paired compare): **render thread better on all 6 shots, −1.4% to −24.8%**
(Rooftop 9.82 → 8.22 ms, Aerial 10.40 → 7.83 ms); frame −2 to −25%; game thread −9 to −15%. GPU +1.7–3% on three shots.
Visual check (`ImageDiff.ps1`): ≤ 0.04% of pixels differ by > 24/255 on any shot.

Still over the 5 ms render budget (7.4–8.2 ms): the remaining render-thread cost isn't actor count any more — next
candidates are shadow views, Lumen scene updates and the 7,465 non-instanced meshes.

**Known issue:** Hero Street shows 3–9 frames/run at ~15.6 ms (2× median, still < 16.7 ms) in the fixed map only.
They're hardware-occlusion-query frames; ruled out cell size, warmup and non-Nanite fallback. Next: Insights trace.

## Weather v3: rain mask, ripples, quality tiers (CoDevKit 0.9)

Sheltered pavement under the shop overhangs now stays dry while the open street gets wet (top-down rain mask), and
puddles ripple while it rains. Per tier, interleaved against the original master at full rain: **Low and Medium — no
measurable cost** (30/30 no significant change each); **High — GPU +0.3–0.6 ms**, entirely Lumen reflections on the
glossier surfaces, the base pass moving only +0.01–0.03 ms. The weather fits every tier's budget; on High/Epic its cost is
set by the wet gloss target.

## Zero errors (CoDevKit 0.8.2)

The last error — 3 small fabric meshes (764–5,163 triangles) rendering translucent materials through Nanite — was
fixed from the editor panel with the `nanite_translucent` fix, option *Nanite off* (same look). Audit: **0 errors**
(from 4 as delivered). `RunCI.ps1` now passes: 1,002 assets validated with 0 errors, the level audit at 0 errors /
2 warnings (14 colour maps kept at 4K on purpose; masked/WPO materials on Nanite).

## Texture memory and material overrides (CoDevKit 0.7)

`RunFix.ps1 -Fix texture_max_size` (fit_budget) capped 33 of the 47 4K textures (roughness, metalness, normals) and
kept all 14 colour maps at 4K: estimate **826 → 450 MB** (budget 512). In game, interleaved 3 pairs: **texture memory
needed −34 to −44%** on the four street cameras (Alley 540 → 325 MB), VRAM −3 to −7%, no timing change, visual
diff ≤ 0.04% of pixels. `-Fix material_overrides` moved the 4 overriding instances onto 2 child masters with no visual
change. Audit: **1 error, 2 warnings** (from 4 / 5). Left: 3 Nanite fabric meshes with translucent materials — an art call
(masked, or Nanite off for those meshes).

## Weather retrofit (CoDevKit 0.6)

`RunRetrofit.ps1 -Map ..._CDK` found one eligible master, `M_Uscans_Basic1` (41 instances); the engine grid material
on the ground was skipped (Material Attributes). One function call node was added; revert round-trips cleanly.

Interleaved, 3 pairs each, Epic: **weather off** = no significant change (the shader is free). **Wet at gloss 0.08** =
GPU +1.0–1.4 ms, entirely Lumen Reflections (0.7 → 2.2–2.7 ms) because glossy wet surfaces fall under Lumen's
0.4 max-roughness-to-trace. **Wet at gloss 0.45** gives most of it back (GPU −0.9 to −1.5 ms vs 0.08). The gloss target
is now a global parameter so art direction picks the look knowing the cost. The budget headroom for weather
(~10% of the master's instructions) turned out not to be the constraint — the lighting response was.

## Runtime profile by quality tier (CoDevKit 0.3)

`RunBenchmark.ps1 -Tiers Epic,High,Low -Views "shadercomplexity,nanite:Overdraw,nanite:RasterMode"` —
1920×1080 at 100% screen percentage, medians of 300 frames, all runs reliable (GPU ~2.5–2.7 GHz, ~130–150 W).
Runs: `Saved/CoDevKit/Bench/hk_profile_{Epic,High,Low}_20261127_*.{json,profile.json,csv}` + PNGs.

| Tier (platform proxy) | Render thread | GPU | VRAM used | Render-target pool peak | Render budget (5 ms) |
|---|---|---|---|---|---|
| Epic (high-end PC) | 8.7–10.9 ms | 5.4–7.5 ms | 4.1–4.6 GB | 1.7 GB | ❌ all 6 shots |
| High (PS5/XSX perf.) | 8.0–11.1 ms | 4.4–6.0 ms | 3.4–3.9 GB | 1.0 GB | ❌ all 6 shots |
| Low (Switch 2/Series S) | 4.6–7.6 ms | 2.2–3.5 ms | 2.4–2.8 GB | 0.5 GB | ❌ 5 of 6 shots |

**Where the GPU goes (Epic):** TSR ~1.0 ms is the single largest pass on every shot, then deferred lighting
(0.5–0.95), Lumen reflections (0.3–0.9), volumetric clouds on open-sky shots (~0.7), shadow depths (~0.5).
Nanite visibility buffer + base pass together are only ~1 ms. On Low, Lumen and most shadow cost disappear and
the GPU frame is dominated by Nanite and TSR (~0.35 ms).

**Conclusion:** the level is **render-thread bound on every tier**. Dropping to Low cuts the GPU by ~60% and the
render thread by ~45% (fewer shadow views to process), yet the render thread stays the bottleneck and over budget
on 5 of 6 shots. Quality settings can't fix this level — the content has to change: the audit's 61,664
individually placed actors (69,129 primitives) are the target for the Fix module's instancing pass.

**Debug views (per shot PNGs):** classic shader complexity shows Nanite surfaces as one flat colour (not a valid
cost view for Nanite) and highlights the masked netting/cables; `nanite:Overdraw` shows heavy overdraw where
air-conditioners, pipes and cables stack on facades; `nanite:RasterMode` shows those small parts falling back to
Nanite's software rasteriser.

### Epic → High, measured properly (CoDevKit 0.4, interleaved 3 pairs)

`RunBenchmark.ps1 -Label il_ab_epic -Tier Epic -AltLabel il_ab_high -AltTier High -Repeat 3` then
`CompareRuns.ps1 -Before il_ab_epic -After il_ab_high` (paired):

- **GPU −19 to −28% on every shot** — TSR −40%, deferred lighting −70%, Lumen reflections −25–40%.
- **Render thread −2 to −6% on 5 of 6 shots** (fewer shadow views to process) — real, but small.
- **Game thread unchanged.** VRAM −17–20%, render-target pool −43%.
- Still over the 5 ms render budget on every shot at High → confirms the content fix is needed.

The same comparison from *sequential* sets claimed −15% render thread; the machine was settling (render thread
11.1 → 8.3 ms over six identical runs). The compare tool now flags that as drift — see Docs/Compare.md.

## Automated audit (CoDevKit 0.2)

`RunAudit.ps1` on the demo level, headless, ~6 s — report `Saved/CoDevKit/Audit/hk_baseline_20261127_170901.html`:
**4 errors, 5 warnings, 2 info.** It reproduced the manual review and corrected it:

- The 7,174 passive actors are **grouping parents with children**, not empty — they can only go after instancing.
- The 46 "non-streaming" textures from `ListTextures` are UI/plugin/render-target textures the level doesn't use.
- New: **3 Nanite fabric meshes render with translucent instance overrides** (`MI_Fabric_1/3`) — unsupported on Nanite.
- `M_Uscans_Basic1` has no World Position Offset; the vertex texture samples need an interactive check.
- Texture memory of what the level actually uses: **826 MB estimated (117 textures)** vs 512 MB budget.

## Baseline vs budget (Day 1, manual)

| Metric | Baseline | Budget | Status |
|---|---|---|---|
| Render thread (median, worst camera) | 10.5 ms (Aerial) | ≤ 5.0 ms | ❌ 2.1× over |
| Render thread (median, street level) | 8.4–9.1 ms | ≤ 5.0 ms | ❌ |
| Game thread | 2.3–2.6 ms | ≤ 1.5 ms | ❌ |
| GPU | 5.1–7.1 ms | ≤ 7.0 ms | ⚠️ at limit (Hero Street 7.1) |
| Draw calls | 88–104 | — | ✅ (Nanite) |
| Static mesh actors | 69,129 (683 unique meshes) | instanced | ❌ |
| Total actors | 76,310 (incl. 7,176 empty grouping actors) | ≤ 10k / cell | ❌ |
| Project texture memory (editor resident) | 594 MB (860 MB full res) | ≤ 512 MB | ❌ |
| 4K textures | 47 | hero only | ⚠️ audit |
| Non-streaming textures | 46 | 0 (world) | ❌ audit |
| Master material PS instructions | 227 | ≤ 250 | ⚠️ ~10% headroom for weather |
| Vertex texture samples on Nanite master | 3 | 0 | ⚠️ investigate WPO |
| Blend-mode / two-sided overrides | 4 MICs | 0 | ⚠️ |
