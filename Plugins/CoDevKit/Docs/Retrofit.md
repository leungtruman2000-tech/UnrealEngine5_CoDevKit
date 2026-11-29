# Retrofit — add shared material features to existing masters

A co-dev partner asks for a feature that touches every surface — rain, snow, dust, damage — on content
someone else built. Doing it by hand means opening each master, rewiring nodes and hoping nothing breaks.
Retrofit does it as a **repeatable, previewable, undoable** batch step, and the benchmark proves the cost.

```
RunRetrofit.ps1 (dry run)  →  -Apply (backup + inject)  →  RunBenchmark -AltSwap (original vs retrofitted)  →  CompareRuns
                                     ↘  -Revert (undo)
```

## What ships

| Asset / code | What it is |
|---|---|
| `/CoDevKit/Retrofit/Weather/MF_CDK_Weather` | Material function: wetness, puddles, snow. Inputs and outputs `BaseColor`, `Metallic`, `Roughness`, `Normal` |
| `/CoDevKit/Retrofit/Weather/MPC_CDK_Weather` | Global parameters `Wetness`, `Puddles`, `Snow`, `Rain` (0–1, default 0 = no change), `WetRoughness` (gloss target, default 0.08) and `RainMaskArea` (vector, written by the controller) |
| `/CoDevKit/Retrofit/Weather/RT_CDK_RainMask` | Top-down capture for the rain mask (RGBA16F 1024², depth in alpha) |
| `CoDevKit Weather Controller` (C++ actor) | Place one in a level; sliders preview live in the editor; interp-able for Sequencer; `SetWeather` for Blueprint |
| `codev.weather <wet> [puddles] [snow] [wet roughness] [rain]` | Console command (game or editor); `codev.weather off` hands control back to controllers |
| `codev.age <age> [sunfade] [grime] [streaks] [moss] [rust] [dust] [ash]` | Console command: sets the age values on every Weather Controller in the level (omitted values unchanged). For showing one effect at a time or benchmarking it: `-Extra "codev.age 0 0 0 0 1"` = moss only |
| `codevkit.retrofit` + `Scripts/RunRetrofit.ps1` | Eligibility check, injection, revert, backup, reports |

The function is **generated from code** (`codevkit.retrofit.build_weather_function`), so the asset can always be
rebuilt identically: `RunRetrofit.ps1 -Project <p> -BuildAssets`. **Revert every master first**: call nodes link to a
function's pins by GUID, so a rebuilt function (a fresh asset — clearing one in place leaves stale nodes) would
leave retrofitted masters disconnected. The builder refuses while it can see a material using the function, and
`inject` refuses a function with duplicate pin names (that once cost a master two connections — restored from backup).

## The weather function

Cheap by design — one extra texture sample and simple maths per pixel, no branches:

| Term | Formula | Why |
|---|---|---|
| Exposure | `up = saturate(VertexNormalWS.z)` | Up-facing surfaces collect water and snow. Vertex normal, not pixel normal (no dependency loop, cheaper) |
| Wetness | `wet = Wetness · CDK_WeatherAmount · lerp(0.65, 1, up)` | Walls get less rain than floors |
| Darkening | `BaseColor · lerp(1, 0.35, wet · Roughness · (1 − Metallic))` | Rough dielectrics (concrete, plaster) soak up water and darken; metal and glossy surfaces don't |
| Gloss | `Roughness → lerp(Roughness, WetRoughness, wet)` | A water film is smooth; the target is global because it decides the Lumen cost (see results) |
| Puddles | `saturate((noise(worldXY / 20 m) + Puddles − 1) · 6) · flat · wet` | Low-frequency world-space noise; only near-flat surfaces (`up > 0.92`), only where wet |
| Snow | `saturate((up + Snow − 1) · 3) · CDK_WeatherAmount` | Grows from flat to steeper surfaces as `Snow` rises; overrides wetness |
| Normal | `lerp(Normal, (0,0,1), max(puddle, 0.7 · snow))` | Water and snow fill in surface detail |

`CDK_WeatherAmount` is a scalar parameter (group *CDK Weather*, default 1) that appears on every material
instance of a retrofitted master — set it to 0 on interiors or anything that must stay dry.

## Weather v3: rain mask, ripples, quality tiers (CoDevKit 0.9)

**Quality tiers.** Every output goes through a Quality Switch, so each material quality level compiles only what it
uses. Material quality follows scalability (`BaseScalability.ini`): Low → Low, Medium → Medium, High/Epic/Cinematic → High.

| Material quality | Weather features | Extra samples |
|---|---|---|
| Low | Wetness + snow | — |
| Medium | + puddles + **rain mask** | noise + rain mask |
| High (High/Epic scalability) | + **rain ripples** in puddles | noise + rain mask |

**Rain mask — sheltered surfaces stay dry.** The Weather Controller captures the area around it from above
(orthographic, `RainMaskSize` = 300 m by default) into `RT_CDK_RainMask` (RGBA16F 1024², 8 MB, ~30 cm/px) and writes
the area into `MPC_CDK_Weather.RainMaskArea` (centre X, centre Y, size, camera height). Per pixel the function reads the
depth of the highest surface above it and multiplies wetness, puddles and snow by
`exposure = saturate((z − top + 60) / 40)`. Lookups are pushed 40 cm along the surface normal so walls sample the open
side (an exposed wall gets wet, a wall under a balcony doesn't). Capture happens on play, when the controller moves, or
with **Capture Rain Mask** in its Details panel; actors tagged `CDK:NoRainMask` (or far bigger than the area, like a sky
sphere) are left out.

Two engine details the capture depends on (both found the hard way on Hong Kong):
- **Depth-only captures (`SCS_SceneDepth`) don't include Nanite** — they only saw the non-Nanite floor under the whole
  city. The mask uses `SCS_SceneColorSceneDepth` (full renderer; depth in alpha).
- **UE5 auto-calculates ortho near/far planes** by default, which makes scene depth relative to a shifted near plane;
  the capture turns `bAutoCalculateOrthoPlanes` / `bUpdateOrthoPlanes` off so depth is the distance from the camera.

**Ripples.** A Custom HLSL node draws expanding rings in two offset layers of 35 cm cells, each on its own random clock;
`MPC.Rain` (controller **Rain**, 5th argument of `codev.weather`) sets how many cells are active. The ring normal is
added only inside puddles.

Verified in the editor on Hong Kong: with full wetness the open street is wet and reflective while the pavement under
the shop overhangs stays dry (mask off: everything wet); ripples appear in puddles with Rain = 1 and not with Rain = 0.

**Cost per tier** (Hong Kong, original master vs v3 at full rain `codev.weather 1 1 0 0.08 1`, interleaved 3 pairs per tier):

| Scalability tier | What runs | Result |
|---|---|---|
| Low | wetness + snow | **no significant change** on 30 / 30 measurements |
| Medium | + rain mask + puddles | **no significant change** on 30 / 30 (base pass +0.01–0.03 ms, within noise) |
| High | + ripples | GPU **+0.3 to +0.6 ms** on 5 of 6 shots (+6–11%): Lumen Reflections 0.3–0.6 → 1.0–1.2 ms; base pass +0.01–0.03 ms |

The new shader features cost nothing measurable; the cost is still the lighting response to gloss on tiers that trace
Lumen reflections (Epic measured on v2: +1.0–1.4 ms at gloss 0.08, −0.9 to −1.5 ms back at gloss 0.45). So the weather is
free on Low/Medium (Switch 2 / Series S proxies) and its High/Epic cost is controlled by one number, `WetRoughness`.

## Refinements (CoDevKit 0.11)

- **Rain soaks and dries.** With **Wet From Rain** (default on), wetness rises while it rains (`SoakTime`, 30 s at full
  rain) and puddles fill more slowly (`PuddleFillTime`, 90 s); after the rain stops surfaces dry over `DryTime` (180 s)
  and puddles over twice that. Wetness / Puddles sliders still act as a minimum. `RainWetness` / `RainPuddles` show the
  current state. (Previously Rain only drove the ripples.)
- **Accumulation builds up (snow, dust, ash).** The surface's brightness stands in for height: cover fills dark
  crevices and low spots first, then flat ground, then spreads onto steeper faces as the amount rises; thick cover
  hides the detail underneath (normal flattening up to 95 %); dust and ash get a soft shaded rim where they thin out.
  No geometry change (real displacement via Nanite tessellation is a possible opt-in for hero meshes).
- **Rust only on rough metal** (metallic > 0.3 *and* roughness > 0.3): glass and polished metal authored as metallic for
  reflections stay clean.
- **Sun fade by saturation.** Fade strength scales with colour saturation (vivid signs fade hard, grey concrete barely)
  and reds shift towards pink-white.
- **Organic breakup.** The age noise is projected in each surface's own plane (no smeared stripes on walls) and mixes
  two rotated scales on Medium+; moss grows outward from wall bottoms, cracks and dark low spots, never on sun-baked faces.
- **Layer order.** Features stack by a fixed layer (age 10 below weather 20) whichever is applied first.

**Cost after the refinements**, both features at once (wet 1, puddles 1, snow 0.3, rain 1, gloss 0.08 + Age 1) vs the
pristine masters, interleaved 3 pairs per tier: **Low 30/30 and Medium 30/30 no significant change; High GPU +0.15 to
+0.5 ms** on 5 shots, mostly Lumen reflections (e.g. 0.28 → 1.12 ms on Alley), base pass +0.03–0.04 ms (not significant).

## Feature 2: `age` — surfaces that have lived (CoDevKit 0.10)

`RunRetrofit.ps1 -Feature age -Material <master> -Apply` injects `MF_CDK_Age`. It goes **underneath** any feature
already there (output ← weather ← age ← their graph), so wetness and snow sit on top of an aged surface; removing
either feature reconnects the chain.

| Effect | Where it appears (the physical reason) | Controller slider |
|---|---|---|
| Sun fade | Open to the sky (UV), strongest on faces turned to the sun: desaturates and lightens | Sun Fade |
| Grime | Where rain doesn't wash (sheltered recesses, under ledges) + an 80 cm splash band along wall bottoms | Grime |
| Streaks | Vertical stains running down walls | Streaks |
| Moss | Damp and shaded faces, ledges and wall bottoms; never on metal | Moss |
| Rust | Metallic surfaces only (reads the master's Metallic input), heavier where sheltered and damp | Rust |
| Dust / sand | Settles on up-facing surfaces, more on the side turned away from the wind | Dust, Wind Yaw |
| Ash / soot | As dust, dark | Ash |

One **Age** slider (0 = new, 1 = decades) adds sun fade, grime, streaks, moss and rust together (each slider = its own
amount + Age × a weight); dust and ash are conditions, not age. The sun direction comes from the level's Directional
Light (or Sun Yaw / Pitch), ground height from the controller. Per material instance: **CDK Age Amount** (0 = stays new,
e.g. hero props or interiors). Sky exposure reuses the rain-mask capture.

Two Custom HLSL nodes per tier (colour + roughness; metallic + normal flattening) keep it compact (41 nodes).
Tiers: **Low** = fade, splash grime, flat rust, dust, ash (one noise sample, no capture lookup); **Medium+** = + sky mask,
sheltered grime, streaks, moss, rust breakup.

Verified on Hong Kong (editor, Hero Street): every effect visible on its own slider; Age 1 bleaches the signage and
posters and darkens the shutters; dust and ash cover the street. Rust shows only on metal, which this street has little of.

**Cost** (Hong Kong, masters before age vs with age at Age 1, interleaved 3 pairs per tier): **Low 30/30, Medium 29/30,
High 30/30 measurements with no significant change**; GPU unchanged on every shot of every tier. (The one flag: Hero Street
game thread +0.2 ms at Medium — a CPU number, not material cost; both sides run the same controller.) Ageing is colour,
roughness and metallic changes, so unlike wet gloss it doesn't change how much Lumen has to trace.

## Foliage (CoDevKit 0.15)

Both functions have a **`Foliage`** input and a **`SubsurfaceColor`** pin. The retrofit wires a `CDK_Foliage` scalar
parameter into `Foliage` on every master it touches — default 1 for foliage masters, 0 otherwise — so any material
instance can switch it (a trunk under a plant master, a hedge under a prop master).

| On foliage (`CDK_Foliage` = 1) | Weather | Age |
|---|---|---|
| Kept | wetness (darker, glossier), snow on up-facing leaves, rain mask | dust, ash |
| Dropped | puddles, ripples (leaves aren't ground) | grime, streaks, moss, rust |
| Changed | subsurface colour (light through the leaf) darkens when wet and whitens under snow — otherwise a snowy leaf still glows green when backlit | sun fade becomes **drying**: leaves turn towards straw and brown, sun-exposed ones first; the subsurface colour dries with them |

**Two-sided leaves.** Both functions take "up" from the vertex normal × `TwoSidedSign`, so the back face of a leaf
(whose vertex normal points the other way) doesn't collect snow on its underside. This applies to every master.

**Which masters are foliage.** A plant word in the master's name (whole words, so "StreetProps" isn't a tree), else
two-sided-foliage or subsurface shading **and** at least half of the master's instances named like plants. Shading
alone isn't evidence: Abandoned City uses two-sided foliage shading for tables, street lamps and a wire fence.

**Limits met on the test levels.** Medieval's grass, elm and cedar masters drive their wind with 2–3 Material
Parameter Collections — UE's limit is 2 and the retrofit needs one — so they are skipped with that reason (and the
tree billboards too, to keep near and far trees consistent). Rainforest's leaf master reads the pixel normal, so it
keeps its own normal.

## How injection works

The function's pins are named after material properties. For each output pin (`BaseColor`, `Metallic`,
`Roughness`, `Normal`, also `Specular`, `EmissiveColor`, `AmbientOcclusion` if a function has them):

1. take the expression currently connected to that property,
2. connect it to the function input of the same name,
3. connect the function output to the property.

The master gets **one new node** — a function call tagged `CDK_Retrofit:<feature>` (its description) — and
nothing else in the graph changes. Any function that follows the naming convention can be retrofitted the same way.

**Eligibility** (otherwise skipped with the reason in the report): master material (not an instance), surface
domain, opaque or masked, not unlit, not already retrofitted, and at least one of the function's properties
connected. Unconnected properties use the function input's default.

**Material Attributes masters** (0.14, including landscape masters): the master's single MaterialAttributes pin is
fed through a tagged adapter — `BreakMaterialAttributes` (from the original source) → every attribute passed through →
`MakeMaterialAttributes` (to the material) — and the steps above run on the Make node's inputs instead of the
property pins. Removing the last feature removes the adapter and reconnects the original source (verified: same
node count and pin source as before, on Medieval's landscape and vertex-paint masters).

**Masters that read the pixel normal.** If the master's colour or specular uses `PixelNormalWS` or a Fresnel (directly
or inside its functions), a Normal output that depends on them would make Normal depend on itself — the material
fails to compile and renders the default material in game. Those masters are detected and keep their authored
Normal: the function still reads it, every other output applies. Verify any retrofit with
`unreal.CoDevKitEditorLibrary.get_material_compile_errors(material)` in an editor with a renderer (empty = compiles),
or by checking a standalone run's log for `Failed to compile Material`.

**Backup and revert.** Before saving a master, its `.uasset` is copied to
`Saved/CoDevKit/Retrofit/Backup/<label>_<time>/`. `-Revert` removes the tagged call and reconnects the original
sources (no backup needed). Tested on Hong Kong: apply → revert → apply gives the same graph (original sources on
every pin, opacity mask untouched, one extra node).

## Measuring the cost

The weather values don't change the shader cost (no branches), so the question is *original master vs
retrofitted master*. Both can't exist at once in place, so `-Apply` writes a **swap manifest** and the benchmark
swaps the original files in for the alt runs (and always puts the retrofitted ones back):

```powershell
RunBenchmark.ps1 -Project <p> -Map <map> -Label wx_on -Extra "codev.weather 1 0.6 0" `
                 -AltLabel wx_orig -AltSwap <Backup>\swap.json -AltExtra "" -Repeat 3
CompareRuns.ps1 -Project <p> -Before wx_orig -After wx_on
```

Run one unmeasured run first after applying: the game compiles the new shaders on first load.

## Results on Hong Kong (Epic, 1080p, interleaved 3 pairs, paired compare)

One master (`M_Uscans_Basic1`, 41 instances) was eligible — it also covers the street paving (`MI_floor`); the
engine template floor plane underneath (`MI_ProcGrid`, Material Attributes) was skipped. Apply / revert / apply
round-trips to the same graph. Compiled cost in the live editor: **258 PS instructions** (≈ +31 for the weather; the
master was 227), slightly over the 250 budget — the audit's `materials.instruction_count` rule flags it.

**Previewing in the editor:** use the Weather Controller's sliders. `codev.weather` is meant for benchmarks and sets a
*console override* that stops controllers writing until `codev.weather off`. Lumen reflections take a moment to
converge after a big change, so judge wet surfaces after a second or two.

| Comparison | GPU | Where |
|---|---|---|
| Retrofitted, weather **off** vs original | **no significant change on all 6 shots** (±1.2%) | The function itself (≈55 nodes, +1 texture sample) is effectively free |
| Retrofitted, **wet** (roughness 0.08, puddles 0.7) vs original | **+1.0 to +1.4 ms** on 5 shots (+16–21%), +0.2 ms on Aerial | Lumen Reflections 0.7 → 2.2–2.7 ms; base pass unchanged (0.60 → 0.63 ms) |
| Wet, gloss **0.45** vs **0.08** | **−0.9 to −1.5 ms** on 5 shots (−11 to −19%); frame −10 to −16% | Lumen Reflections −51 to −71% (e.g. 2.41 → 0.69 ms); lands within ~0.4 ms of the original (separate run sets) |

**The cost of weather isn't the shader — it's the lighting response.** Wet surfaces become glossy, and Lumen
only traces reflections for surfaces below `r.Lumen.Reflections.MaxRoughnessToTrace` (0.4 by default): drop most of a
city below that and Lumen starts tracing nearly every pixel. That's why the gloss target is a global parameter
(`MPC_CDK_Weather.WetRoughness`, `WetRoughness` on the controller, 4th argument of `codev.weather`): art direction can
pick the look, and the benchmark shows what each choice costs per tier.

## Running it

```powershell
RunRetrofit.ps1 -Project <p> -Map /Game/Maps/City                         # dry run: masters the map uses
RunRetrofit.ps1 -Project <p> -Material /Game/M_Master -Apply              # inject (backup + swap manifest)
RunRetrofit.ps1 -Project <p> -Material /Game/M_Master -Apply -Revert      # undo
```

Python: `codevkit.retrofit.run("weather", map_path=..., materials=[...], dry_run=False, revert=False)`.
Reports: `Saved/CoDevKit/Retrofit/<label>_<time>.{json,md}`.

## Limits

- In-place change to the partner's master (with backup and revert). In production this goes through their source
  control like any other change.
- Instruction counts need compiled shaders → check in the interactive editor (Material Stats) or with the
  interactive audit; the headless run reports texture samples and node counts only.
- World-space puddles move with moving objects' world position; fine for static environments.
- Masters that already reference 2 Material Parameter Collections (UE's limit) are skipped: the retrofit needs one.
- Translucent and unlit masters are skipped. Masters that read the pixel normal keep their own Normal (no snow/dust
  normal softening on them).
