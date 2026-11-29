# Fix

Safe, previewable content fixes for a partner's project. Every fix:

- has a **dry run** that reports exactly what would change (the default),
- writes to a **copy of the map** (`<Map>_CDK`) when applied, leaving the original untouched — so you can
  benchmark both **interleaved** and audit both side by side,
- runs as a single **editor transaction** (Ctrl+Z in an interactive editor),
- writes a **report** (JSON + Markdown) to `<Project>/Saved/CoDevKit/Fix`.

## Run it

```powershell
# Preview
Plugins\CoDevKit\Scripts\RunFix.ps1 -Project <.uproject> -Fix instancing -Map /Game/Maps/City
# Apply to a copy (/Game/Maps/City_CDK)
Plugins\CoDevKit\Scripts\RunFix.ps1 -Project <.uproject> -Fix instancing -Map /Game/Maps/City -Apply
# Then prove it
Plugins\CoDevKit\Scripts\RunBenchmark.ps1 -Project <.uproject> -Map /Game/Maps/City -Label before `
    -AltMap /Game/Maps/City_CDK -AltLabel after -Repeat 3
Plugins\CoDevKit\Scripts\CompareRuns.ps1 -Project <.uproject> -Before before -After after -Open
Plugins\CoDevKit\Scripts\RunAudit.ps1 -Project <.uproject> -Map /Game/Maps/City_CDK -Label after
```

Options: `-OutMap <path>` (default `<Map>_CDK`), `-Overwrite` (replace an existing copy), `-InPlace` (modify the
source map — not recommended; you lose the baseline), `-Label`, `-Budget`.

From the editor:

```python
import codevkit
codevkit.fix.run("instancing", "/Game/Maps/City")                                   # dry run
codevkit.fix.run("instancing", "/Game/Maps/City", out_map="/Game/Maps/City_CDK", dry_run=False)
codevkit.fix.run("instancing", dry_run=False)                                       # the open level, in place, undoable
```

## Fixes

### `instancing` — repeated StaticMeshActors → instanced components

Resolves audit findings `level.repeated_mesh_actors` and `level.primitive_count`, then removes the grouping
actors left empty (`level.grouping_actors` / `level.empty_actors`).

**Eligible actors** — anything else is skipped and counted with a reason in the report:

| Requirement | Why |
|---|---|
| `StaticMeshActor` with a mesh | Blueprints and other actors may carry logic |
| Static mobility | Movable/stationary objects may be animated or scripted |
| No actor tags | Tags are often how gameplay code finds actors |
| No attached child actors | Removing a parent would break the hierarchy |
| No components besides its mesh | Extra components (lights, audio, triggers) would be lost |
| Not tagged `CoDevKit:Ignore` | Explicit opt-out |
| Its mesh has ≥ `min_copies` eligible placements | Instancing a mesh used three times buys nothing |

**Grouping.** One actor per square cell (`cell_size`, default 50 m) holds one component per unique
*(mesh, mirrored?, property values)*. Property values are compared through reflection on every per-component
render/collision setting CoDevKit preserves (materials overrides, shadow flags, lighting channels, custom depth,
draw distance, bounds scale, WPO settings, visibility, collision `BodyInstance`, overlap events, …) — the report
lists them. Actors with different values never share a component, so nothing is silently lost. Mirrored
(negative-scale) transforms get their own component so face culling stays correct.

**Component type.** Groups that render through Nanite (Nanite mesh *and* every effective material opaque or
masked) → `InstancedStaticMeshComponent` (Nanite culls per instance, never takes part in HW occlusion). Everything
else — non-Nanite meshes, or Nanite meshes with a translucent material that fall back to the classic pipeline —
→ `HierarchicalInstancedStaticMeshComponent` (per-instance LOD and culling). The report counts both.

**Saving.** The source map is loaded, fixed in memory and *saved as* the copy; the source is never saved.
`-Overwrite` replaces an existing copy.

**Settings** (budget file):

```json
"rules": { "level.repeated_mesh_actors": { "min_copies": 50 } },
"fix":   { "instancing": { "cell_size": 5000, "folder": "CoDevKit/Instanced" } }
```

**Known limits**

- References *to* the removed actors (level Blueprint, sequencer bindings, other actors' soft references) are not
  rewritten — that's why actors with tags are skipped by default. Check the dry-run list on projects that reference
  placed props by name.
- Per-instance data the source actors didn't have (custom primitive data) isn't created; actors that differ in it
  aren't detected (CoDevKit compares component properties, not per-primitive custom data).
- World Partition levels: grouping is per level today; per-WP-cell grouping is planned.
- **Foliage painted on the replaced actors is kept** (v0.13): before an actor is deleted its foliage is re-based onto
  the instanced component (`AInstancedFoliageActor::MoveInstancesToNewComponent`). Before 0.13 the engine deleted
  that foliage with its base actor — found on Abandoned City, where instancing silently removed 272 of 525 foliage
  instances.

### Levels with streaming sublevels (v0.13)

A level fix applied to a copy copies **the persistent level and every streaming sublevel** (`<Sub>_CDK`, next to the
copy), points the copy at the sublevel copies (C++ `RetargetStreamingLevels`), opens it, applies the fix there and
saves every changed level. Only `*_CDK` levels are ever written; a change in any other level is listed under "not
saved" in the report. Found on the Tropical Rainforest demo, whose persistent level holds 1 actor and whose 765 others
live in two sublevels of the original pack: a "save as" of the persistent level alone would have lost the fix
(or, saved, changed the pack's own sublevels). The open level must be saved before a fix copies it.

- **Material usage flags are set** (0.13.1): instanced components need *Used with Instanced Static Meshes* on their
  masters. The editor sets missing flags on the fly, so a copy looks right in the editor but a standalone game or
  cooked build renders the default grid material (Abandoned City's curbs). The fix sets the flags (backed up) and
  lists them in its report.

### `material_usage` — usage flags the level needs (asset fix)

Sets *Used with Instanced Static Meshes* (for ISM/HISM components) and *Used with Nanite* (for Nanite meshes) on the
base materials that render them without the flag (`materials.missing_usage_flags`). Check a standalone run's log for
`missing usage flag … Default Material will be used in game` — after the fix there should be none.

### `default_materials` — slots showing the engine grid (asset fix)

Fills mesh slots that are empty or hold `WorldGridMaterial`, only from evidence in the asset: a material **named like
the slot** (import keeps names; nearest folder wins), or the material of a **near-identically named slot on the same
mesh** (`ParaphetBuilding` empty, `ParapethBuilding` → `MI_Tileable_Concrete`; similarity ≥ 0.85). Anything else is
listed for a person. Copies whose component overrides the slot aren't counted.

### `empty_actors` — remove empty actors

Deletes actors whose only components are scene/billboard/arrow components and that have no attached children
(import leftovers, old pivots). Grouping parents are kept until their children are gone.

### `lights` — light mobility and draw distances (level fix)

Two changes, both from the audit's lighting rules:

- **Static / Stationary → Movable** when the project disables static lighting (`r.AllowStaticLighting=False`, the
  Lumen default). Those lights are never baked and already render as Movable, so nothing changes on screen; the
  level just stops hiding their cost. Lights with Static children attached are skipped (that would be a mobility
  error). Lights whose Blueprint construction script sets their mobility revert on load — the audit after the fix
  shows them; change the Blueprint.
- **Max Draw Distance** on local lights that have none, in levels with at least `lights.no_draw_distance.min_lights`
  local lights: `radius × draw_distance_per_radius` (8) clamped to 40–200 m, fading over the last 20%. Lights wider
  than `skip_radius_above` (50 m) are key/fill lights and are left alone.

### `legacy_lighting` — remove baked-lighting volumes (level fix)

Deletes Lightmass Importance Volumes, Lightmass Portals / Character Indirect Detail Volumes and Precomputed
Visibility Volumes when static lighting is disabled (they do nothing then). AtmosphericFog, BSP and reflection
captures are reported by the audit but left for a person: they still render something.

### `decals` — fade out decals that never fade (level fix)

Sets Fade Screen Size (`fix.decals.fade_screen_size`, the engine default 0.01) on decals that have 0.

### `foliage` — foliage type settings (asset fix)

Changes the **foliage types** (where the settings live; the instance components copy them), using the same plan the
`foliage.*` audit rules report:

| Change | When | Value |
|---|---|---|
| End Cull Distance | type never culls | where its bounds shrink to `cull_at_pixels` (8) at 1080p / 90°: ≈ radius × 135, min 30 m; types that would exceed `max_cull_distance` (600 m: big trees) are left to HLOD |
| Cast Shadow off | radius ≤ `small_radius` (80 cm) and ≥ 1,000 instances | grass, flowers, small debris |
| WPO Disable Distance | material has WPO and no cut-off | half the cull distance (or 50 m if uncapped) |
| NoCollision | radius ≤ `collision_radius` (80 cm) and ≥ 1,000 instances | small plants |

Asset types are saved in place (backed up, revertible); **local** foliage types (stored inside the level's foliage
actor) are changed in the level. The open level's foliage is refreshed at once and saved (headless) — the instance
components keep their own copy of the settings, and a standalone game never re-syncs them. Other levels using the
same types are **not** reliably updated: the engine re-syncs on editor load only when the level recorded the type's
update GUID (the Medieval original kept its old values). Run the fix on each level that uses the types (it then only
refreshes and saves them). The swap manifest includes the level files, so `-AltSwap` benchmarks work.
`RunFix.ps1 -Fix foliage -Map <map> [-Apply]`, `-Revert <report.json> -Apply`.

### Asset fixes: changed in place, backed up, revertible

The texture, material and foliage fixes change **shared assets** (textures, material instances, foliage types), which every level uses, so they can't
work on a map copy. Instead each apply backs up every `.uasset` it saves to `Saved/CoDevKit/Fix/Backup/<label>_<time>/`,
writes a **swap manifest** there for interleaved benchmarks, and records every old value in its report:

```powershell
RunFix.ps1 -Project <p> -Fix texture_max_size -Map <map>                 # dry run (scope = textures the map uses)
RunFix.ps1 -Project <p> -Fix texture_max_size -Map <map> -Apply
RunBenchmark.ps1 ... -Label fixed -AltLabel orig -AltSwap <Backup>\swap.json -Repeat 3   # orig runs use the backups
RunFix.ps1 -Project <p> -Fix texture_max_size -Revert <report.json> -Apply              # undo exactly
```

### `texture_max_size` — fit texture memory to the budget

Sets **Maximum Texture Size** (non-destructive: the source pixels stay in the asset) on textures above the cap
(`textures.max_size.max`, 2048), skipping `allow_patterns` / `fix.texture_max_size.keep_patterns` (heroes), UI and
virtual textures. Also clears **Never Stream** on power-of-two textures with mips.

Default mode **`fit_budget`** caps only until estimated memory is under `textures.memory_total` minus 10% headroom,
**least-visible channels first**: roughness → metal → specular → AO → masks → normals → colour, biggest first
within each. Mode `all` caps every oversized texture. On Hong Kong: 47 4K textures → 33 capped (roughness,
metalness, normals), all 14 colour maps kept at 4K; estimate 826 → 450 MB (`all` would give 338 MB).

### `material_overrides` — sanctioned child masters instead of instance overrides

Groups the instances a level uses by (parent, overridden base properties), creates one child master per group
next to the parent (`<Parent>_<Blend>[_2S]`, a copy with the values baked in), reparents the instances and clears
their overrides (parameter values kept). Groups that put translucency on Nanite meshes are flagged: that's an art
decision (masked, or Nanite off for those meshes). Trade-off: the child is a copy, so later edits to the parent
graph must be repeated in it — the cost of making the variant visible and budgetable. Child masters made from a
retrofitted master carry the retrofit (revert it on them too).

### `nanite_translucent` — translucent materials on Nanite meshes (an art call, so it takes an option)

Nanite only rasterises opaque and masked materials. Two valid answers:

| Option | What it does | Trade-off |
|---|---|---|
| `nanite_off` (default, recommended) | Turns Nanite off on the affected meshes | Same look; small cost for small meshes. Meshes over `meshes.non_nanite_high_poly` with one LOD are flagged (generate LODs) |
| `masked` | Moves the offending instances onto a masked variant of their master (`<Master>_Masked[_2S]`, reused or created) | Keeps Nanite; the material changes everywhere it's used |

Panel: the confirmation asks which (Yes / No / Cancel). Script: `RunFix.ps1 -Fix nanite_translucent -Map <map> -Option nanite_off|masked [-Apply]`.
On Hong Kong both options clear the audit's last error (1 → 0); the fabric meshes are 764–5,163 triangles, so `nanite_off`
is essentially free.

## Verify a fix

1. **Audit diff:** `RunAudit.ps1` on the fixed copy, then `CompareRuns.ps1 -AuditBefore/-AuditAfter`.
2. **Interleaved benchmark + compare:** see the top of this page.
3. **Visual check:** `Scripts/ImageDiff.ps1 -BenchDir <...\Bench> -A <orig run> -B <fixed run>` → per shot, mean
   absolute pixel difference and % of pixels differing by > 24/255. Compare against two runs of the *same* map
   (temporal AA makes identical content differ slightly). Missing or moved geometry shows up as % over threshold.

## Results on Abandoned Hong Kong

Dry run 6 s, apply 15 s (headless):

- **61,664** StaticMeshActors (89 meshes with ≥ 50 copies) → **1,205** Nanite ISM components in **17** cell actors;
  every mesh had exactly one property variant. Skipped: 7,463 (mesh < 50 copies), 2 (not static).
- **6,314** grouping actors removed as they emptied (nested hierarchies need several passes).
- **76,316 → 8,355 actors**; primitives 69,129 → 8,670; map file 113.7 MB → 22.2 MB.
- **Audit:** `repeated_mesh_actors`, `primitive_count`, `actor_count` resolved; errors 4 → 2.
- **Interleaved benchmark (3 pairs, Epic):** render thread better on all 6 shots, −1.4% to −24.8%
  (aerial 10.40 → 7.83 ms); frame −2 to −25%; game thread −9 to −15%.
- **Visual:** ≤ 0.04% of pixels differ by > 24/255 on any shot (noise pair: 0%); mean diff ≤ 0.5 on five shots, 2.1 on
  the alley (slight global lighting change, likely Lumen reacting to the new primitive layout).

**Known issue — Hero Street p99.** The first benchmark view shows 3–9 frames per run at ~15.5–16 ms (2× median, still
under 16.7 ms) that the original doesn't. Evidence so far: the spike frames are hardware-occlusion-query frames
(`BeginOcclusionTests` draw calls, render-thread `EventWait/Visibility`); they vanish with `r.AllowOcclusionQueries 0`;
they are **not** caused by cell size (15 m cells: same), warmup (600 frames: same), or non-Nanite fallback (all
components render through Nanite, whose proxies never take part in HW occlusion). Next step: an Unreal Insights trace
(`RunBenchmark.ps1 -Trace`) of that view. GPU is also +1.7–3% on three shots (Nanite base pass +0.06–0.08 ms).

### Texture and material-override fixes (CoDevKit 0.7, on the instanced copy)

| | Result |
|---|---|
| `texture_max_size` (fit_budget) | 33 of 47 4K textures capped (13 roughness, 5 metalness, 13 normals, 2 masks); estimate 826 → 450 MB; apply 7 s |
| Texture memory in game (interleaved, 3 pairs) | **textures needed −34 to −44%** on the four street shots (Alley 540 → 325 MB), VRAM −3 to −7%; timings: no significant change on 30/30 |
| Visual | mean diff ≤ 0.93/255, ≤ 0.04% of pixels over threshold (noise pair ≤ 0.19) |
| `material_overrides` | 4 instances → 2 child masters (`M_Uscans_Basic1_Masked_2S`, `_Translucent_2S`); fabric group flagged (translucent on Nanite) |
| Visual | 0% of pixels over threshold on all shots; timings unchanged |
| Audit | errors 2 → **1**, warnings 3 → **2** (left: translucent fabric on Nanite = art decision; 14 kept 4K colour maps) |
