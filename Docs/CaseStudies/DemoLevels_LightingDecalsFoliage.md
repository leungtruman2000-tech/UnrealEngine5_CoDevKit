# Case study: four more partner levels — lighting, decals, foliage (CoDevKit 0.13)

Four third-party levels (Fab / Marketplace; not redistributed) added as test cases after Hong Kong, chosen because
each has problems Hong Kong didn't: dynamic city lighting, Blueprint-heavy buildings with decals, painted and
procedural foliage, streaming sublevels, legacy particles.

| Level | Actors | What's special |
|---|---|---|
| Abandoned City Exterior | 2,906 | 2,737 StaticMeshActors, 151 decals, painted foliage on meshes, 5 Cascade smoke emitters |
| FC Medieval | 622 | building Blueprints (591 decals inside them), landscape, 50k procedural + painted foliage |
| CyberPunk City Layout | 761 | night city: 123 lights (Static/Stationary), 97 decals, BSP, 10 reflection captures |
| Tropical Rainforest (daytime) | 770 | persistent level with **two streaming sublevels** in the pack; 489k foliage instances |

All four use the project's renderer settings: Lumen GI + reflections, virtual shadow maps, **static lighting
disabled**.

## 1. What the 0.12 audit missed

Before this work the audit only looked at meshes, materials and textures. CyberPunk got **0 findings**; the others
only got texture and instancing findings. Lights, decals, foliage, particles and legacy actors weren't looked at, and
the textures of decal and landscape materials weren't counted (Medieval: 1,832 → 2,060 MB once they were).

0.13 adds 18 rules (`audit/rules_scene.py`). Highlights per level:

| Level | New findings |
|---|---|
| CyberPunk | all 123 lights Static/Stationary but never baked (static lighting off → rendered as Movable); 119/119 local lights without draw distance; 56 shadowed local lights (budget 32), up to 9 overlapping one spot; 33 shadowed volumetric lights; 1 light with a 330 m radius; 38 legacy actors (27 BSP brushes, 10 reflection captures, a Lightmass volume); a landscape with no material |
| Medieval | 591 decals (budget 300) inside building Blueprints; 13 foliage types (43,653 instances) that never cull |
| Abandoned City | 51 decals with projection boxes over 20 m; AtmosphericFog (deprecated), Lightmass volume, reflection capture; a foliage type that never culls; 5 Cascade emitters |
| Rainforest | 8 foliage types without cull distance (the pack already sets cull and WPO distances on most of its 75 types) |

## 2. Fixes, and three bugs the new levels exposed

| Level | Applied (copy `<level>_CDK`) |
|---|---|
| CyberPunk | `lights`: 123 → Movable, draw distance on 121 (the 330 m light left alone); `legacy_lighting`: Lightmass volume removed |
| Medieval | `foliage`: end cull distance on 13 types (145–555 m, from screen size) |
| Abandoned City | `instancing` (2,906 → 916 actors), `legacy_lighting`, `foliage` (1 type) |
| Rainforest | `instancing` (770 → 393 actors, inside the sublevel copy), `foliage` (4 sapling types) |

Bugs found and fixed on the way — each would have been a silent data loss on a partner's level:

1. **Instancing deleted painted foliage.** Foliage painted onto a StaticMeshActor is based on its component; the
   engine deletes it with the actor. Abandoned City lost 272 of its 525 foliage instances in the first run. The
   instancing fix now re-bases that foliage onto the new instanced component first (525 kept).
2. **Level fixes lost changes in sublevels.** Rainforest's persistent level holds 1 actor; 765 live in two sublevels
   of the pack. "Save as copy" wrote only the persistent level, so the instancing disappeared on reload. Level fixes
   now copy the level *and* its sublevels, point the copy at the sublevel copies, and only ever save `_CDK` levels.
3. **Blueprint dynamic materials crashed the audit** (flickering-light Blueprints in CyberPunk create transient MIDs).

And one mistake of mine, recorded because it changed a pack file: while undoing an early foliage run, the revert
re-saved the Rainforest pack's `TropicalRainforestBiome_Procedural` sublevel without a backup. The content is the
same (the foliage types had just been restored; 75 types / 489,242 instances verified), but saves of a level in
place now always back up every level file first.

## 3. Measured (interleaved, 3 pairs, Epic, 1080p, paired significance rule)

| Level | Verdict | Render thread | GPU |
|---|---|---|---|
| CyberPunk (lights) | **16 better / 0 worse** / 4 n.s. | −7.5 … −21.7 % | **−6.7 … −23.3 %** (aerial 8.64 → 6.62 ms) |
| Abandoned City (instancing, foliage, usage flags) | 0 better / 0 worse / 20 n.s. (corrected, see below) | trend −0.3 … −9.5 %, n.s. | n.s. |
| Medieval (foliage cull) | 0 better / 1 worse (p99, one shot) / 19 n.s. | n.s. | n.s. |
| Rainforest (instancing, foliage cull) | 0 better / 1 worse (p99, one shot) / 19 n.s. | n.s. | n.s. |

- CyberPunk: the gain is shadow projection — 2.0 → 0.55 ms at the aerial view — from distant shadowed lights that
  now stop at their draw distance. Mobility → Movable alone changes nothing on screen or in cost (they already were).
- Medieval and Rainforest: no measurable change at the authors' camera views. The culled types sit at 145–555 m,
  mostly beyond what those views show, and the levels are GPU-bound on things the defaults deliberately leave alone
  (Rainforest: 250k trailing-root instances casting shadows; turning that off is an art call). The p99 flags swing
  both ways between shots (−15 % / +57 %), i.e. hitch noise, not a regression the averages show. Reported as is.

### Correction: the first Abandoned City result was flattered by a CoDevKit bug

The first run reported 7 better / 0 worse (render −1.7 … −11.3 %). A retrofit screenshot later showed the alley's
curb stones as the grey checker grid in game. The game log said why: `MI_Sidewalk_Stone missing usage flag
InstancedStaticMeshes! Default Material will be used in game.` The instancing fix had turned 1,324 curb/wall actors
into instanced components whose master (`M_Master_VertexPainted`) — and the glass master, 295 copies — lacked *Used
with Instanced Static Meshes*. The editor sets missing usage flags on the fly, so the copy looked right in the editor;
a standalone game (and a cooked build) can't, and renders the cheap default material instead — which is part of why
the copy measured faster. The pack also shipped two Nanite masters without *Used with Nanite* (3 warnings in the
original level too), a curb mesh slot set to `WorldGridMaterial`, and an empty parapet slot (a misspelt duplicate of
a named one).

Fixes: the instancing fix now sets the usage flags it needs (backed up); a new rule
(`materials.missing_usage_flags`) and fix (`material_usage`) cover levels instanced elsewhere and Nanite; another
(`meshes.default_material` / `default_materials`) fills slots from evidence in the asset. Re-run with every usage
warning gone from both levels' logs: **0 better / 0 worse / 20 no significant change** — the instancing removed 1,990
actors, but this level's frame time sits elsewhere (translucency, below). Hong Kong was checked: its masters already
had the flag, so its results stand.

## 4. The biggest cost wasn't in any static check

Abandoned City's ground camera `04_Ground3` ran at 27 ms GPU, of which **Translucency 19–20 ms**. The camera sits
5.9 m from a Cascade smoke emitter (`P_Smoke4`). Attribution with an interleaved A/B on the same copy —
`-AltExtra "ShowFlag.Particles 0"`, 2 pairs:

| Shot | GPU with particles | without | |
|---|---|---|---|
| 04_Ground3 | 26.81 ms | 6.07 ms | **−77 %** |
| 03_Ground2 | 10.17 ms | 7.17 ms | −30 % |
| 01_Aerial | 10.99 ms | 8.66 ms | −21 % |

Five smoke emitters cost more than everything else the audit found put together. Overdraw depends on where the
camera is, so no static rule can size it; the audit now flags Cascade systems (`fx.cascade_emitters`, legacy in UE5)
and points at this measurement, and the benchmark docs describe the show-flag A/B as the way to attribute a pass.
The fix — Niagara with distance culling / fade near the camera, or lower translucency resolution — is an FX
artist's call, so CoDevKit reports it rather than changing it.

## Takeaways

- Audit rules have to read the project's renderer settings: "Static light" means nothing in a Lumen project.
- Fixes must survive the level's structure — sublevels, foliage bases, Blueprint construction scripts — or they
  silently lose work. Each of those surfaced only on a new partner level, which is why every fix re-audits.
- Measure before claiming: two of four levels didn't move, and the largest cost was found by the benchmark, not
  the audit.
