"""Audit rules for lighting, decals, foliage and scene setup.

Same contract as :mod:`codevkit.audit.rules`: pure functions ``fn(data, cfg) -> list[Finding]`` over the plain data
gathered in ``collect.py`` (``data.lights``, ``data.decals``, ``data.foliage``, ``data.landscapes``, ``data.legacy``,
``data.project``). Thresholds come from the budget; :mod:`codevkit.fix_scene` and :mod:`codevkit.fix_foliage`
apply the automatic fixes using the same helpers, so a fix changes exactly what the audit reports.
"""

import math

from .rules import finding, _short


# --- Lighting ------------------------------------------------------------------------------------

def renders_dynamic(light, project):
    """Static/Stationary lights are only baked when the project allows static lighting; otherwise they are rendered
    exactly like Movable lights (Lumen projects ship with r.AllowStaticLighting=False)."""
    return light["mobility"] == "MOVABLE" or not project.get("allow_static_lighting", True)


def _shadowed_local(data):
    return [l for l in data.lights if l["local"] and l["visible"] and l["shadows"] and renders_dynamic(l, data.project)]


def _label(l):
    return l["actor"] if l["owner_class"] in ("PointLight", "SpotLight", "RectLight") else "%s › %s" % (l["actor"], l["component"])


def unbaked_static_lights(data, cfg):
    if data.project.get("allow_static_lighting", True):
        return []
    hits = [l for l in data.lights if l["mobility"] in ("STATIC", "STATIONARY")]
    if not hits:
        return []
    items = [{"name": _label(l), "detail": "%s, %s%s" % (l["type"], l["mobility"].lower(), ", shadows" if l["shadows"] else "")}
             for l in hits]
    return [finding(
        "lights.unbaked_static", cfg,
        "%d Static/Stationary lights in a project without baked lighting" % len(hits),
        "The project disables static lighting (r.AllowStaticLighting=False), so these lights are never baked: they render "
        "as Movable lights, %d of them with dynamic shadows. The editor labels hide their real cost." % sum(l["shadows"] for l in hits),
        count=len(hits), items=items,
        fix="Set them to Movable so the level shows what it costs, then budget them as dynamic lights.",
        auto_fix="lights")]


def shadowed_local_lights(data, cfg):
    limit = cfg.get("max", 32)
    lights = _shadowed_local(data)
    if len(lights) <= limit:
        return []
    lights.sort(key=lambda l: -(l["radius"] or 0))
    items = [{"name": _label(l), "detail": "%s, radius %.0f cm" % (l["type"], l["radius"] or 0)} for l in lights]
    return [finding(
        "lights.shadowed_local", cfg,
        "%d shadow-casting local lights (budget %d)" % (len(lights), limit),
        "Each shadowed point/spot/rect light renders its own shadow depth (virtual shadow map pages, or cube maps).",
        value=len(lights), limit=limit, count=len(lights), items=items,
        fix="Turn shadows off on fill and decorative lights (signs, small fixtures); keep them on the few key lights. "
            "A max draw distance (automatic fix) stops distant ones rendering at all.")]


def max_overlap(lights):
    """Largest number of lights whose radius reaches the position of one of them (sampled at each light)."""
    worst, where = 0, None
    for a in lights:
        n = sum(1 for b in lights if math.dist(a["location"], b["location"]) <= (b["radius"] or 0))
        if n > worst:
            worst, where = n, a
    return worst, where


def shadow_overlap(data, cfg):
    limit = cfg.get("max", 4)
    lights = _shadowed_local(data)
    if len(lights) > 4000:   # O(n²) guard; budgets that large have other problems first
        lights = lights[:4000]
    worst, where = max_overlap(lights)
    if worst <= limit:
        return []
    covering = [b for b in lights if math.dist(where["location"], b["location"]) <= (b["radius"] or 0)]
    covering.sort(key=lambda b: -(b["radius"] or 0))
    items = [{"name": _label(b), "detail": "radius %.0f cm, %.0f cm away" % (b["radius"] or 0, math.dist(where["location"], b["location"]))}
             for b in covering]
    return [finding(
        "lights.shadow_overlap", cfg,
        "Up to %d shadowed lights overlap one spot (budget %d)" % (worst, limit),
        "At %s, %d shadow-casting lights reach the same pixels: their shading and shadow cost add up there." % (_label(where), worst),
        value=worst, limit=limit, count=len(covering), items=items,
        fix="Shrink attenuation radii to what each light visibly lights, merge clustered lights, or drop shadows on all but one.")]


def no_draw_distance(data, cfg):
    min_lights = cfg.get("min_lights", 16)
    local = [l for l in data.lights if l["local"] and l["visible"] and renders_dynamic(l, data.project)]
    if len(local) < min_lights:
        return []
    hits = [l for l in local if not l["max_draw_distance"]]
    if not hits:
        return []
    items = [{"name": _label(l), "detail": "radius %.0f cm%s" % (l["radius"] or 0, ", shadows" if l["shadows"] else "")} for l in hits]
    return [finding(
        "lights.no_draw_distance", cfg,
        "%d of %d local lights have no max draw distance" % (len(hits), len(local)),
        "Without one they are culled only by the view frustum: every light in front of the camera is shaded and "
        "shadowed, however far away it is.",
        count=len(hits), items=items,
        fix="Set Max Draw Distance (and a fade range) in proportion to each light's radius.",
        auto_fix="lights")]


def large_radius(data, cfg):
    limit = cfg.get("max_radius", 3000)
    hits = [l for l in data.lights if l["local"] and l["visible"] and (l["radius"] or 0) > limit]
    if not hits:
        return []
    hits.sort(key=lambda l: -l["radius"])
    items = [{"name": _label(l), "detail": "radius %.0f cm%s" % (l["radius"], ", shadows" if l["shadows"] else "")} for l in hits]
    return [finding(
        "lights.large_radius", cfg,
        "%d local lights with an attenuation radius over %d cm" % (len(hits), limit),
        "Light cost scales with the screen area and geometry inside the radius; a huge radius also defeats draw-distance culling.",
        count=len(hits), limit=limit, items=items,
        fix="Reduce the radius to where the light visibly falls off (inverse-squared lights are dark long before it); use the "
            "sky light / Lumen for broad fill.")]


def volumetric_shadowed(data, cfg):
    if not data.project.get("volumetric_fog"):
        return []
    hits = [l for l in _shadowed_local(data) if l["volumetric"] > 0]
    if len(hits) <= cfg.get("max", 8):
        return []
    items = [{"name": _label(l), "detail": "volumetric scattering %.2f" % l["volumetric"]} for l in hits]
    return [finding(
        "lights.volumetric_shadowed", cfg,
        "%d shadowed lights scatter into volumetric fog" % len(hits),
        "Shadowed lights that affect volumetric fog render extra shadow work for the fog volume.",
        count=len(hits), items=items,
        fix="Set Volumetric Scattering Intensity to 0 on lights whose shafts aren't part of the look.")]


# --- Decals --------------------------------------------------------------------------------------

def decal_count(data, cfg):
    limit = cfg.get("max", 300)
    decals = [d for d in data.decals if d["visible"]]
    if len(decals) <= limit:
        return []
    by_owner = {}
    for d in decals:
        by_owner[d["owner_class"]] = by_owner.get(d["owner_class"], 0) + 1
    items = [{"name": k, "detail": "%d decals" % v} for k, v in sorted(by_owner.items(), key=lambda kv: -kv[1])]
    return [finding(
        "decals.count", cfg,
        "%d decals (budget %d)" % (len(decals), limit),
        "Every deferred decal is a draw over the surfaces inside its box, every frame it's on screen.",
        value=len(decals), limit=limit, items=items,
        fix="Bake repeated grime/dirt into the surface (vertex paint, detail masks, mesh decals); keep projected decals for "
            "unique storytelling.")]


def decal_large(data, cfg):
    limit = cfg.get("max_extent", 1000)
    hits = [d for d in data.decals if d["visible"] and max(d["extent"]) > limit]
    if not hits:
        return []
    hits.sort(key=lambda d: -max(d["extent"]))
    items = [{"name": d["actor"] if d["owner_class"] == "DecalActor" else "%s › %s" % (d["actor"], d["component"]),
              "detail": "box %s cm (%s)" % (" × ".join(str(2 * e) for e in d["extent"]), _short(d["material"]))} for d in hits]
    return [finding(
        "decals.large_projection", cfg,
        "%d decals with a projection box over %d m" % (len(hits), 2 * limit // 100),
        "Large decal boxes shade every pixel of every surface inside them and bleed onto props that pass through the box.",
        count=len(hits), limit=limit, items=items,
        fix="Fit the box to the surface: thin depth (X), size only as large as the texture covers.")]


def decal_no_fade(data, cfg):
    hits = [d for d in data.decals if d["visible"] and d["fade_screen_size"] <= 0]
    if not hits:
        return []
    items = [{"name": d["actor"], "detail": _short(d["material"])} for d in hits]
    return [finding(
        "decals.no_fade", cfg,
        "%d decals never fade out" % len(hits),
        "Fade Screen Size 0 keeps a decal rendering at any distance, even when it covers a few pixels.",
        count=len(hits), items=items,
        fix="Set Fade Screen Size (engine default 0.01).", auto_fix="decals")]


# --- Foliage -------------------------------------------------------------------------------------

def foliage_radius(f):
    return (f.get("bounds_radius") or 0) * (f.get("scale_max") or 1)


def _uses_wpo(data, f):
    for mpath in f.get("materials", []):
        m = data.materials.get(mpath)
        base = data.materials.get((m or {}).get("base") or mpath) if m else None
        if base and "MP_WorldPositionOffset" in base.get("connected_inputs", []):
            return True
    return False


def _fname(f):
    return _short(f.get("mesh") or f["type"])


def _fdetail(f, extra):
    return "%s instances, %.0f cm radius%s" % (format(f["instances"], ","), foliage_radius(f), extra)


def cull_distance_for(radius, fix_cfg):
    """Distance (cm) at which an instance's bounds shrink to ``cull_at_pixels`` on a 1080p screen with a 90° FOV:
    projected size ≈ 2r · (1080/2) / distance. Rounded to 5 m; 0 (leave uncapped) above ``max_cull_distance``,
    where big trees belong to HLOD / distance meshes instead."""
    px = float(fix_cfg.get("cull_at_pixels", 8))
    d = radius * 1080.0 / px
    if d > fix_cfg.get("max_cull_distance", 60000):
        return 0
    return int(max(fix_cfg.get("min_cull_distance", 3000), round(d / 500.0) * 500))


def foliage_plan(data, fix_cfg):
    """What the foliage fix would change per foliage type: {type_path: {setting: (old, new)}} — shared by the rules."""
    small = fix_cfg.get("small_radius", 80)
    coll_r = fix_cfg.get("collision_radius", 80)
    min_n = fix_cfg.get("min_instances", 100)
    wpo_frac = fix_cfg.get("wpo_disable_fraction", 0.5)
    wpo_default = fix_cfg.get("wpo_disable_distance", 5000)
    plan = {}
    for f in data.foliage:
        if f["instances"] < min_n:
            continue
        r = foliage_radius(f)
        ch = {}
        end = f["cull"][1]
        if not end:
            new_end = cull_distance_for(r, fix_cfg)
            if new_end:
                ch["cull_end"] = (0, new_end)
                end = new_end
        if f["cast_shadow"] and r <= small and f["instances"] >= fix_cfg.get("shadow_min_instances", 1000):
            ch["cast_shadow"] = (True, False)
        if not f["wpo_disable_distance"] and _uses_wpo(data, f):
            ch["wpo_disable_distance"] = (0, int(end * wpo_frac) if end else wpo_default)
        if f["collision_enabled"] and r <= coll_r and f["instances"] >= fix_cfg.get("collision_min_instances", 1000):
            ch["collision"] = ((f["collision_profile"], f["collision_enabled"]), ("NoCollision", 0))
        if ch:
            plan[f["type"]] = ch
    return plan


def _foliage_hits(data, cfg, key):
    plan = foliage_plan(data, cfg.get("_fix", {}))   # budget fix.foliage, injected by audit.run
    return [(f, plan[f["type"]][key]) for f in data.foliage if key in plan.get(f["type"], {})]


def foliage_no_cull(data, cfg):
    hits = _foliage_hits(data, cfg, "cull_end")
    if not hits:
        return []
    hits.sort(key=lambda h: -h[0]["instances"])
    items = [{"name": _fname(f), "path": f["type"], "detail": _fdetail(f, " → cull at %d m" % (new // 100))} for f, (_, new) in hits]
    return [finding(
        "foliage.no_cull_distance", cfg,
        "%d foliage types never cull (%s instances)" % (len(hits), format(sum(f["instances"] for f, _ in hits), ",")),
        "With End Cull Distance 0, small foliage is drawn, shadowed and animated to the horizon, where it covers less than a pixel.",
        count=len(hits), value=sum(f["instances"] for f, _ in hits), items=items,
        fix="Set End Cull Distance on the foliage type where an instance shrinks to a few pixels (automatic fix: ~8 px at "
            "1080p, so grass ~75 m, shrubs ~150 m); large trees are left to HLOD.",
        auto_fix="foliage")]


def foliage_small_shadows(data, cfg):
    hits = _foliage_hits(data, cfg, "cast_shadow")
    if not hits:
        return []
    hits.sort(key=lambda h: -h[0]["instances"])
    items = [{"name": _fname(f), "path": f["type"], "detail": _fdetail(f, "")} for f, _ in hits]
    return [finding(
        "foliage.small_shadow_casters", cfg,
        "%d small foliage types cast shadows (%s instances)" % (len(hits), format(sum(f["instances"] for f, _ in hits), ",")),
        "Grass-sized instances add shadow-depth geometry for shadows a few pixels big; with WPO they also keep invalidating "
        "virtual shadow map pages.",
        count=len(hits), items=items,
        fix="Turn Cast Shadow off on the foliage type (contact shadows / AO cover the grounding); keep it on shrubs and trees.",
        auto_fix="foliage")]


def foliage_wpo_distance(data, cfg):
    hits = _foliage_hits(data, cfg, "wpo_disable_distance")
    if not hits:
        return []
    hits.sort(key=lambda h: -h[0]["instances"])
    items = [{"name": _fname(f), "path": f["type"], "detail": _fdetail(f, " → WPO off past %d m" % (new // 100))} for f, (_, new) in hits]
    return [finding(
        "foliage.wpo_no_disable_distance", cfg,
        "%d animated foliage types run wind at every distance" % len(hits),
        "World Position Offset (wind) on every instance costs vertex work, forces Nanite's programmable rasteriser and "
        "invalidates cached virtual shadow map pages each frame — even where the motion is invisible.",
        count=len(hits), items=items,
        fix="Set World Position Offset Disable Distance on the foliage type (about half its cull distance).",
        auto_fix="foliage")]


def foliage_small_collision(data, cfg):
    hits = _foliage_hits(data, cfg, "collision")
    if not hits:
        return []
    hits.sort(key=lambda h: -h[0]["instances"])
    items = [{"name": _fname(f), "path": f["type"], "detail": _fdetail(f, ", %s" % f["collision_profile"])} for f, _ in hits]
    return [finding(
        "foliage.small_collision", cfg,
        "%d small foliage types have collision (%s instances)" % (len(hits), format(sum(f["instances"] for f, _ in hits), ",")),
        "Physics bodies for small plants cost memory and physics-scene time, and snag the player and camera.",
        count=len(hits), items=items,
        fix="Set the foliage type's collision to NoCollision.", auto_fix="foliage")]


def foliage_instances(data, cfg):
    limit = cfg.get("max", 500000)
    total = sum(f["instances"] for f in data.foliage)
    if total <= limit:
        return []
    top = sorted(data.foliage, key=lambda f: -f["instances"])
    items = [{"name": _fname(f), "path": f["type"], "detail": _fdetail(f, ", cull %s m" % (f["cull"][1] // 100 if f["cull"][1] else "∞"))} for f in top]
    return [finding(
        "foliage.instance_count", cfg,
        "%s foliage instances (budget %s)" % (format(total, ","), format(limit, ",")),
        "Instances loaded in this level. Memory, culling and shadow cost all scale with the count.",
        value=total, limit=limit, items=items,
        fix="Lower density on the foliage types (or enable density scaling for low tiers); stream foliage with World Partition.")]


# --- Effects -------------------------------------------------------------------------------------

def cascade_emitters(data, cfg):
    hits = [f for f in data.fx if f["system"] == "cascade"]
    if not hits:
        return []
    by_tpl = {}
    for f in hits:
        by_tpl.setdefault(f["template"], []).append(f["actor"])
    items = [{"name": _short(t), "path": t, "detail": "%d × (%s)" % (len(a), ", ".join(a[:6]))} for t, a in
             sorted(by_tpl.items(), key=lambda kv: -len(kv[1]))]
    return [finding(
        "fx.cascade_emitters", cfg,
        "%d legacy Cascade particle systems" % len(hits),
        "Cascade is superseded by Niagara in UE5 (no scalability/culling budgets of its own). Their cost is translucent "
        "overdraw, which no static check can size: measure it — benchmark with -AltExtra \"ShowFlag.Particles 0\".",
        count=len(hits), items=items,
        fix="Convert to Niagara with scalability (distance culling, max instances per tier); keep smoke cards off the "
            "camera's path or fade them near it; lower the translucency resolution for large soft effects.")]


# --- Scene setup ---------------------------------------------------------------------------------

_LEGACY_ADVICE = {
    "LightmassImportanceVolume": "baked lighting only; does nothing with static lighting disabled",
    "LightmassPortal": "baked lighting only",
    "LightmassCharacterIndirectDetailVolume": "baked lighting only",
    "PrecomputedVisibilityVolume": "baked visibility only",
    "AtmosphericFog": "deprecated in UE5 (converted to a Sky Atmosphere at load); replace it with a Sky Atmosphere actor",
    "Brush": "BSP geometry: no Nanite, no instancing, rebuilt on load; convert to static meshes",
    "SphereReflectionCapture": "unused for opaque surfaces with Lumen reflections; keep only where translucency needs it",
    "BoxReflectionCapture": "unused for opaque surfaces with Lumen reflections",
    "PlaneReflectionCapture": "planar reflection: renders the scene again; Lumen covers most uses",
}


def legacy_actors(data, cfg):
    hits = {}
    for cls, n in data.legacy.items():
        if cls in ("SphereReflectionCapture", "BoxReflectionCapture") and not data.project.get("lumen_reflections"):
            continue
        if cls.startswith("Lightmass") or cls == "PrecomputedVisibilityVolume":
            if data.project.get("allow_static_lighting", True):
                continue
        hits[cls] = n
    if not hits:
        return []
    items = [{"name": cls, "detail": "%d × — %s" % (n, _LEGACY_ADVICE.get(cls, ""))} for cls, n in sorted(hits.items(), key=lambda kv: -kv[1])]
    removable = any(c.startswith("Lightmass") or c == "PrecomputedVisibilityVolume" for c in hits)
    return [finding(
        "scene.legacy_actors", cfg,
        "%d legacy / baked-lighting actors" % sum(hits.values()),
        "Actors left from a baked-lighting or UE4 setup that do nothing (or something unexpected) in this project.",
        count=sum(hits.values()), items=items,
        fix="Remove the baked-lighting-only volumes (automatic fix); replace deprecated actors and BSP by hand.",
        auto_fix="legacy_lighting" if removable else None)]


def landscape_material(data, cfg):
    hits = [l for l in data.landscapes if not l["material"]]
    if not hits:
        return []
    return [finding(
        "scene.landscape_no_material", cfg,
        "%d landscapes without a material" % len(hits),
        "A landscape with no material renders the engine's default grid and can't receive the project's surface features.",
        count=len(hits), items=[{"name": l["actor"], "detail": l["class"]} for l in hits],
        fix="Assign the landscape material (or hide/delete the landscape if it's a leftover blockout).")]


def unbound_post_process(data, cfg):
    unbound = [p for p in data.post_process if p["unbound"]]
    if len(unbound) <= 1:
        return []
    return [finding(
        "scene.unbound_post_process", cfg,
        "%d unbound post-process volumes" % len(unbound),
        "Several unbound volumes blend by priority; settings fight each other and are hard to reason about.",
        count=len(unbound), items=[{"name": p["actor"]} for p in unbound],
        fix="Keep one unbound volume for the level's look; make the others bound to their areas.")]


RULES = {
    "lights.unbaked_static": unbaked_static_lights,
    "lights.shadowed_local": shadowed_local_lights,
    "lights.shadow_overlap": shadow_overlap,
    "lights.no_draw_distance": no_draw_distance,
    "lights.large_radius": large_radius,
    "lights.volumetric_shadowed": volumetric_shadowed,
    "decals.count": decal_count,
    "decals.large_projection": decal_large,
    "decals.no_fade": decal_no_fade,
    "foliage.no_cull_distance": foliage_no_cull,
    "foliage.small_shadow_casters": foliage_small_shadows,
    "foliage.wpo_no_disable_distance": foliage_wpo_distance,
    "foliage.small_collision": foliage_small_collision,
    "foliage.instance_count": foliage_instances,
    "fx.cascade_emitters": cascade_emitters,
    "scene.legacy_actors": legacy_actors,
    "scene.landscape_no_material": landscape_material,
    "scene.unbound_post_process": unbound_post_process,
}
