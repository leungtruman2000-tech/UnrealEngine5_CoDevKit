"""Level fixes for lighting, decals and baked-lighting leftovers (run through :func:`codevkit.fix.run`, which writes
the result to a copy of the map and the report).

lights            Static/Stationary → Movable when the project has no baked lighting (no visual change: they already
                  render as Movable); Max Draw Distance + fade range on local lights that have none, from their radius.
legacy_lighting   Delete Lightmass importance/portal/volume actors when static lighting is disabled (they do nothing).
decals            Fade Screen Size on decals that never fade.

Each step returns ``{"changed": n, "changes": [{actor, component, set, was}], "skipped": [...]}``.
"""

import unreal

from . import budget as budget_mod
from .audit import collect as collect_mod

MAX_LISTED = 400


def _actors():
    return unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()


def _ignored(actor, budget):
    tag = budget.get("scope", {}).get("ignore_actor_tag", "CoDevKit:Ignore")
    return any(str(t) == tag for t in actor.tags)


def _static_lighting_allowed():
    return collect_mod._project_settings()["allow_static_lighting"]


def _record(out, actor, comp, setv, was):
    out["changed"] += 1
    if len(out["changes"]) < MAX_LISTED:
        out["changes"].append({"actor": actor.get_actor_label(), "component": comp.get_name(), "set": setv, "was": was})


def fix_lights(budget, dry_run=True):
    cfg = budget.get("fix", {}).get("lights", {})
    rule = budget_mod.rule(budget, "lights.no_draw_distance") or {}
    allow_static = _static_lighting_allowed()
    per_r = float(cfg.get("draw_distance_per_radius", 8))
    dmin, dmax = float(cfg.get("min_draw_distance", 4000)), float(cfg.get("max_draw_distance", 20000))
    fade = float(cfg.get("fade_fraction", 0.2))
    skip_r = float(cfg.get("skip_radius_above", 5000))
    out = {"changed": 0, "changes": [], "skipped": [], "movable": 0, "draw_distance": 0,
           "static_lighting_allowed": allow_static}

    lights = []
    for actor in _actors():
        if _ignored(actor, budget):
            continue
        for comp in actor.get_components_by_class(unreal.LightComponent):
            lights.append((actor, comp))
    local_count = sum(1 for _, c in lights if isinstance(c, unreal.LocalLightComponent))
    do_distance = local_count >= int(rule.get("min_lights", 16))

    for actor, comp in lights:
        setv, was = {}, {}
        mobility = collect_mod._enum_name(comp.get_editor_property("mobility")).upper()
        if cfg.get("set_movable", True) and not allow_static and mobility in ("STATIC", "STATIONARY"):
            # A Static child under a Movable light would be a mobility error: leave those lights for a human.
            static_kids = [c for c in comp.get_children_components(True)
                           if collect_mod._enum_name(c.get_editor_property("mobility")).upper() == "STATIC"]
            if static_kids:
                out["skipped"].append("%s › %s: has Static children attached" % (actor.get_actor_label(), comp.get_name()))
            else:
                setv["mobility"], was["mobility"] = "MOVABLE", mobility
        if do_distance and isinstance(comp, unreal.LocalLightComponent) and not comp.get_editor_property("max_draw_distance"):
            radius = float(comp.get_editor_property("attenuation_radius") or 0)
            if radius > skip_r:
                out["skipped"].append("%s › %s: radius %.0f cm (key/fill light)" % (actor.get_actor_label(), comp.get_name(), radius))
            else:
                dist = round(min(dmax, max(dmin, radius * per_r)))
                setv["max_draw_distance"], was["max_draw_distance"] = dist, 0.0
                setv["max_distance_fade_range"] = round(dist * fade)
                was["max_distance_fade_range"] = float(comp.get_editor_property("max_distance_fade_range") or 0)
        if not setv:
            continue
        out["movable"] += "mobility" in setv
        out["draw_distance"] += "max_draw_distance" in setv
        _record(out, actor, comp, setv, was)
        if dry_run:
            continue
        comp.modify()
        if "mobility" in setv:
            comp.set_mobility(unreal.ComponentMobility.MOVABLE)
        for prop in ("max_draw_distance", "max_distance_fade_range"):
            if prop in setv:
                comp.set_editor_property(prop, float(setv[prop]))
    out["local_lights"] = local_count
    out["distance_applied"] = do_distance
    return out


def remove_baked_lighting_actors(budget, dry_run=True):
    out = {"changed": 0, "changes": [], "skipped": []}
    if _static_lighting_allowed():
        out["skipped"].append("static lighting is enabled in this project: Lightmass volumes are kept")
        return out
    targets = [a for a in _actors() if a.get_class().get_name() in collect_mod._BAKED_ONLY and not _ignored(a, budget)]
    for a in targets:
        out["changed"] += 1
        out["changes"].append({"actor": a.get_actor_label(), "component": a.get_class().get_name(), "set": {"deleted": True}, "was": {}})
    if targets and not dry_run:
        unreal.get_editor_subsystem(unreal.EditorActorSubsystem).destroy_actors(targets)
    return out


def fix_decals(budget, dry_run=True):
    value = float(budget.get("fix", {}).get("decals", {}).get("fade_screen_size", 0.01))
    out = {"changed": 0, "changes": [], "skipped": []}
    for actor in _actors():
        if _ignored(actor, budget):
            continue
        for comp in actor.get_components_by_class(unreal.DecalComponent):
            if (comp.get_editor_property("fade_screen_size") or 0) > 0:
                continue
            _record(out, actor, comp, {"fade_screen_size": value}, {"fade_screen_size": 0.0})
            if not dry_run:
                comp.modify()
                comp.set_editor_property("fade_screen_size", value)
    return out


STEPS = {"lights": fix_lights, "legacy_lighting": remove_baked_lighting_actors, "decals": fix_decals}
