# Audit

Checks a level — and the meshes, materials and textures it actually uses — against the project
[budget](Budget.md), and writes a report a partner can read.

```
collect (one pass over the level & its assets)  →  rules (pure functions)  →  findings  →  JSON / Markdown / HTML
```

## Run it

**Headless (CI, no editor window):**

```powershell
Plugins\CoDevKit\Scripts\RunAudit.ps1 -Project D:\Proj\Game.uproject -Map /Game/Maps/City -Label baseline [-Open]
    [-Budget extra.json] [-FailOn error|warning|never] [-Engine <UnrealEditor-Cmd.exe>]
```

- Exit code: `0` nothing at/above `-FailOn` (default `error`), `1` findings at/above it, `2` the audit failed to run.
- Runs `UnrealEditor-Cmd -run=pythonscript` with `-nullrhi`. On Abandoned Hong Kong (76k actors, 683 meshes,
  45 materials, 117 textures) the audit itself takes ~6 s (4 s of it loading the map), ~25 s end to end.

**In the editor (Python console, Editor Utility Widget, or CoDevKitMCP):**

```python
import codevkit
r = codevkit.audit.run()                                         # the open level
r = codevkit.audit.run("/Game/Maps/City", label="baseline")       # load a map first
print(r["summary"], r["report_paths"]["html"])
```

Interactive runs also check compiled shader instruction counts (`materials.instruction_count`).

## Output

`<Project>/Saved/CoDevKit/Audit/<label>_<YYYYMMDD_HHMMSS>.{json,md,html}`

- **HTML** — for people: summary tiles, findings by severity (errors expanded), items, why it matters, how to fix.
- **Markdown** — for repos, pull requests and handover docs.
- **JSON** — everything, including the raw collected data (`data.level`, `data.meshes`, `data.materials`,
  `data.textures`), for scripts, the Fix module, and comparisons between audits.

Each finding:

```jsonc
{ "rule": "level.repeated_mesh_actors", "severity": "error",
  "title": "89 meshes placed as 61,664 individual actors", "summary": "...",
  "value": 61664, "limit": null, "count": 89,
  "items": [ { "name": "SM_pipes_014", "path": "...", "detail": "7305 StaticMeshActors", "examples": ["..."] } ],
  "items_total": 89, "why": "...", "fix": "...", "auto_fix": "instancing" }
```

`auto_fix` names the CoDevKit Fix that resolves the finding (`RunFix.ps1 -Fix <name>`, see [Fix.md](Fix.md)):
`instancing`, `empty_actors`; ids starting with `planned:` are fixes not implemented yet.

## Rules

| Rule id | Default | Thresholds | Checks |
|---|---|---|---|
| `level.repeated_mesh_actors` | error | `min_copies` 50 | Meshes placed as ≥ N separate StaticMeshActors (should be instanced) |
| `level.empty_actors` | warning | — | Actors with only scene/billboard components and **no** attached children |
| `level.grouping_actors` | info | — | Passive actors that only parent other actors (imported hierarchies) |
| `level.primitive_count` | error | `max` 10,000 | Rendering primitive components in the level (editor-only sprites excluded) |
| `level.actor_count` | warning | `max` 20,000 | Actors in the level, with the top classes |
| `meshes.nanite_programmable_raster` | warning | — | Nanite meshes whose (effective) materials use WPO, PDO, displacement or masking |
| `meshes.nanite_unsupported_material` | error | — | Nanite meshes with translucent/unsupported (effective) blend modes |
| `meshes.non_nanite_high_poly` | warning | `max_triangles` 50,000 | Dense non-Nanite meshes with a single LOD |
| `meshes.default_material` | error | — | Mesh slots that are empty or hold `WorldGridMaterial`, shown by at least one placed copy (fix: `default_materials`) |
| `materials.missing_usage_flags` | error | — | Masters lacking *Used with Instanced Static Meshes* / *Used with Nanite* for geometry they render on — default material in game (fix: `material_usage`) |
| `materials.instruction_count` | warning | `max_ps` 250, `max_vs` 400 | Compiled shader instructions of base materials — **interactive editor only** |
| `materials.texture_samples` | warning | `max` 8 | Texture sample nodes in base material graphs (compile-free) |
| `materials.base_property_overrides` | warning | — | Instances overriding blend mode / two-sided / shading model (extra permutations) |
| `textures.max_size` | warning | `max` 2048, `allow_patterns` | Textures above the size cap (after Max Texture Size / LOD bias); estimated saving |
| `textures.non_streaming` | error | `min_size` 256 | Textures that can't stream: Never Stream, non-power-of-two, no mips |
| `textures.non_power_of_two` | warning | — | Non-power-of-two textures |
| `textures.memory_total` | error | `max_mb` 512 | Estimated full-res memory of the textures the level uses (meshes, decals, landscape), by LOD group |

### Lighting, decals, foliage, scene (v0.13, `audit/rules_scene.py`)

| Rule id | Default | Thresholds | Checks | Auto fix |
|---|---|---|---|---|
| `lights.unbaked_static` | warning | — | Static/Stationary lights in a project with `r.AllowStaticLighting=False`: never baked, rendered as Movable | `lights` |
| `lights.shadowed_local` | warning | `max` 32 | Shadow-casting point/spot/rect lights that render dynamically | — |
| `lights.shadow_overlap` | warning | `max` 4 | Most shadowed lights whose radius reaches one spot (sampled at every light) | — |
| `lights.no_draw_distance` | warning | `min_lights` 16 | Local lights without Max Draw Distance, in levels with at least N of them | `lights` |
| `lights.large_radius` | warning | `max_radius` 3000 | Local lights with a huge attenuation radius | — |
| `lights.volumetric_shadowed` | warning | `max` 8 | Shadowed lights scattering into volumetric fog (only if the height fog has it on) | — |
| `decals.count` | warning | `max` 300 | Visible decal components, by owner class (Blueprint decals included) | — |
| `decals.large_projection` | warning | `max_extent` 1000 | Decal boxes over 20 m | — |
| `decals.no_fade` | warning | — | Fade Screen Size 0 (never culled by size) | `decals` |
| `foliage.no_cull_distance` | warning | `fix.foliage` | Foliage types with End Cull Distance 0 that the fix would cap (size-based) | `foliage` |
| `foliage.small_shadow_casters` | warning | `fix.foliage` | Small, numerous types casting shadows | `foliage` |
| `foliage.wpo_no_disable_distance` | warning | `fix.foliage` | Types whose material has WPO (wind) and no WPO disable distance | `foliage` |
| `foliage.small_collision` | warning | `fix.foliage` | Small, numerous types with collision | `foliage` |
| `foliage.instance_count` | warning | `max` 500,000 | Foliage instances loaded with the level | — |
| `fx.cascade_emitters` | warning | — | Legacy Cascade particle systems, by template (cost = overdraw: measure with `-AltExtra "ShowFlag.Particles 0"`) | — |
| `scene.legacy_actors` | warning | — | Lightmass volumes without static lighting, AtmosphericFog, BSP brushes, reflection captures under Lumen | `legacy_lighting` |
| `scene.landscape_no_material` | error | — | Landscapes with no material | — |
| `scene.unbound_post_process` | warning | — | More than one unbound post-process volume | — |

Foliage is read per **foliage type** (C++ `DescribeFoliage`), not per component: the type owns the settings and the
fix changes the type. The foliage rules call the same `foliage_plan()` as the fix, so the audit lists exactly what
the fix would change (thresholds live in the budget's `fix.foliage`). Lighting rules read the project's renderer
settings (`r.AllowStaticLighting`, Lumen, VSM) — a Static light means something different in a Lumen project.

### What "used by the level" means

Meshes: every StaticMesh on a StaticMeshComponent or ISM in the level. Materials: mesh slot materials plus
component overrides, decal materials and landscape materials, and their parent chains (dynamic material
instances made by Blueprints count as their parent asset). Textures: what each *referenced* material renders with — an
instance's texture parameter values plus textures its base samples directly. Base-material parameter
defaults that every instance overrides are **not** counted. Textures elsewhere in the project are out of
scope for a level audit, which is why it reports fewer problems than a raw `ListTextures` dump.

### Texture memory estimate

Imported size → capped by Max Texture Size → shifted by LOD bias → × bytes per pixel for the compression
setting (BC1 0.5, BC3/BC5/BC7/G8 1, BGRA8 4, RGBA16F 8, …; `TC_Default`/`TC_Masks` use BC1 or BC3 depending
on alpha) → × 4/3 for mips. It's an estimate of the full-resolution footprint, not of what's resident at a
given moment (streaming decides that). Cross-check: on Hong Kong it gives 826 MB for the 117 textures the level
uses vs 860 MB that `ListTextures` reports at full resolution for all 166 project textures (the other 49 are
mostly small UI/plugin textures).

### Known limits

- **Shader instruction counts need an interactive editor.** In commandlets the Material Editor statistics
  crash with rendering enabled and return zeros with `-nullrhi`, so the rule reports itself as skipped.
- Only the loaded level is scanned; World Partition cells that aren't loaded aren't included (WP support is planned).
- Material inspection is done in C++ (`UCoDevKitEditorLibrary.DescribeMaterial`) because looping over all
  `EMaterialProperty` values from Python crashes the editor in 5.8.

## Adding a rule

1. Gather any new facts in `codevkit/audit/collect.py` (rules must not call the engine).
2. Write `fn(data, cfg) -> [finding(...)]` in `codevkit/audit/rules.py` (or `rules_scene.py` for lighting /
   decals / foliage / scene) and register it in that module's `RULES`.
3. Add its defaults (with `why`) to `Budgets/Default.json`.
4. Document it in the table above.
