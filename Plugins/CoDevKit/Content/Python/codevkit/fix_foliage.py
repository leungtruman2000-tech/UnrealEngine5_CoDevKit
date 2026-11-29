"""CoDevKit foliage fix — cull distance, shadows, wind distance and collision on foliage types.

Foliage settings belong to the **foliage type** (``UFoliageType`` asset); the instance components copy them. So the
fix changes the types — what a co-dev partner would hand back — not the components:

* **End Cull Distance** by size for types that never cull (``fix.foliage.cull_by_radius``; large trees left to HLOD),
* **Cast Shadow off** on small, numerous types (grass, roots, flowers),
* **World Position Offset Disable Distance** on types whose material has wind and no cut-off,
* **NoCollision** on small, numerous types.

The rules in ``audit/rules_scene.py`` use the same plan (:func:`foliage_plan`), so the audit lists exactly what this
changes. The open level's foliage components are refreshed and saved (they keep their own copy of the settings; a
standalone game never re-syncs them). Other levels using the types aren't reliably refreshed on load — run the fix on
each. Assets and levels are backed up; ``revert`` restores every old value from the report.

    codevkit.fix_foliage.run("/Game/Maps/Forest")                  # dry run
    codevkit.fix_foliage.run("/Game/Maps/Forest", dry_run=False)   # apply
    codevkit.fix_foliage.revert("<Saved/CoDevKit/Fix/...json>")
"""

import datetime
import json
import os
import time

import unreal

from . import assets, budget as budget_mod
from .audit.rules_scene import foliage_plan, foliage_radius


def _world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def plan(budget, data):
    cfg = budget.get("fix", {}).get("foliage", {})
    raw = foliage_plan(data, cfg)
    by_type = {f["type"]: f for f in data.foliage}
    changes = []
    for type_path, ch in sorted(raw.items(), key=lambda kv: -by_type[kv[0]]["instances"]):
        f = by_type[type_path]
        c = {"type": type_path, "mesh": f.get("mesh"), "instances": f["instances"], "radius": round(foliage_radius(f)),
             "set": {k: v[1] for k, v in ch.items()}, "was": {k: v[0] for k, v in ch.items()}}
        c["local"] = not f.get("is_asset")   # stored inside the level's foliage actor: changing it changes the level
        if not budget_mod.path_in_scope(budget, type_path.split(".", 1)[0]):
            c["skipped"] = "outside the budget's content roots"
        changes.append(c)
    return changes


def _set(ft, key, value):
    if key == "cull_end":
        iv = ft.get_editor_property("cull_distance")
        iv.max = int(value)
        ft.set_editor_property("cull_distance", iv)
    elif key == "cast_shadow":
        ft.set_editor_property("cast_shadow", bool(value))
    elif key == "wpo_disable_distance":
        ft.set_editor_property("world_position_offset_disable_distance", int(value))
    elif key == "collision":
        profile, enabled = value
        unreal.CoDevKitEditorLibrary.set_foliage_type_collision(ft, profile or "None", int(enabled))


def _apply(changes, values_key, backup=None):
    world = _world()
    done = []
    for c in changes:
        if c.get("skipped") or not c[values_key]:
            continue
        ft = unreal.find_object(None, c["type"]) if c.get("local") else unreal.load_asset(c["type"])
        if not ft:
            c["skipped"] = "could not load (is its level open?)"
            continue
        if backup and not c.get("local"):
            backup.save(c["type"])
        ft.modify()
        for key, value in c[values_key].items():
            _set(ft, key, value)
        if not c.get("local") and not unreal.EditorAssetLibrary.save_loaded_asset(ft, False):
            raise RuntimeError("could not save " + c["type"])
        c["refreshed_actors"] = unreal.CoDevKitEditorLibrary.refresh_foliage_type(world, ft)
        done.append(c["type"])
    return done


def _save_level(map_path, backup):
    """Save the level and its dirty sublevels (foliage actors often live in a sublevel); every level file is backed
    up first. Sublevels that aren't CoDevKit copies are saved too — this is an in-place asset fix, like textures."""
    from .fix import save_levels
    return ", ".join(save_levels(map_path, allow_originals=True, backup=backup)["saved"]) or None


def run(map_path, dry_run=True, label=None, budget_path=None, out_dir=None):
    from .audit import collect as collect_mod
    started = time.time()
    budget, sources = budget_mod.load(extra_path=budget_path)
    data = collect_mod.collect(budget, map_path=map_path)
    changes = plan(budget, data)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    label = label or "foliage"
    out_dir = out_dir or os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Fix")
    manifest, level_saved = None, None
    if not dry_run:
        backup = assets.Backup(os.path.join(out_dir, "Backup", "%s_%s" % (label, stamp)))
        from .fix import level_packages
        for pkg in level_packages():   # the levels change too (refreshed components, local types): back them up first
            backup.save(pkg)
        if _apply(changes, "set", backup):
            # Standalone game doesn't re-sync foliage from changed types (only the editor does), so the level is saved
            # with its refreshed components. Headless: here; in the panel the user saves (the level is left dirty).
            if map_path:
                level_saved = _save_level(data.map_path, backup)
            manifest = backup.write_manifest()
    totals = {"types": len(data.foliage), "instances": sum(f["instances"] for f in data.foliage),
              "changed_types": sum(1 for c in changes if not c.get("skipped")),
              "changed_instances": sum(c["instances"] for c in changes if not c.get("skipped"))}
    return _report({"fix": "foliage", "label": label, "timestamp": stamp, "dry_run": dry_run, "map": data.map_path,
                    "budget": {"sources": sources}, "totals": totals, "changes": changes, "swap_manifest": manifest,
                    "level_saved": level_saved, "duration_s": round(time.time() - started, 1)}, out_dir)


def revert(report_path, dry_run=False, out_dir=None):
    with open(report_path, encoding="utf-8") as f:
        src = json.load(f)
    restored = [dict(c, set=c["was"], was=c["set"]) for c in src.get("changes", []) if not c.get("skipped") and c.get("was")]
    if not dry_run:
        for c in restored:
            c["set"] = {k: tuple(v) if k == "collision" else v for k, v in c["set"].items()}
        open_map = _world().get_path_name().split(".", 1)[0]
        headless = bool(src.get("map")) and open_map != src["map"]
        if headless:   # local types live in the level: open it, revert, save
            unreal.EditorLoadingAndSavingUtils.load_map(src["map"])
        stamp0 = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = assets.Backup(os.path.join(out_dir or os.path.dirname(report_path), "Backup",
                                            "%s_revert_%s" % (src.get("label", "foliage"), stamp0)))
        _apply(restored, "set", backup)
        if headless:
            _save_level(src["map"], backup)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return _report({"fix": "foliage", "label": src.get("label", "foliage") + "_revert", "timestamp": stamp,
                    "dry_run": dry_run, "revert_of": report_path, "map": src.get("map"), "totals": {},
                    "changes": restored, "swap_manifest": None, "duration_s": 0}, out_dir or os.path.dirname(report_path))


def _report(r, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, "%s_%s" % (r["label"], r["timestamp"]))
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(r, f, indent=1)
    with open(base + ".md", "w", encoding="utf-8") as f:
        f.write(to_markdown(r))
    r["report_paths"] = {"json": base + ".json", "md": base + ".md"}
    return r


def describe(c):
    parts = []
    for k, v in c["set"].items():
        was = c["was"].get(k)
        if k == "cull_end":
            parts.append("cull %s → %s" % ("∞" if not was else "%d m" % (was // 100), "%d m" % (v // 100) if v else "∞"))
        elif k == "cast_shadow":
            parts.append("shadows off" if not v else "shadows on")
        elif k == "wpo_disable_distance":
            parts.append("wind off past %d m" % (v // 100) if v else "wind at all distances")
        elif k == "collision":
            parts.append("collision %s → %s" % (was[0] if was else "?", v[0]))
    return ", ".join(parts)


def to_markdown(r):
    t = r.get("totals") or {}
    out = ["# CoDevKit Fix — foliage (%s%s)\n" % ("revert, " if r.get("revert_of") else "", "dry run" if r["dry_run"] else "applied")]
    if t:
        out += ["| | |", "|---|---|", "| Map | %s |" % r["map"],
                "| Foliage types changed | %d of %d (%s of %s instances) |" % (
                    t["changed_types"], t["types"], format(t["changed_instances"], ","), format(t["instances"], ",")),
                "| Level saved | %s |" % (r.get("level_saved") or "—"), "| Duration | %ss |" % r["duration_s"], ""]
    if r.get("swap_manifest"):
        out.append("Backups + swap manifest: `%s`\n" % r["swap_manifest"])
    out += ["| Foliage type | Instances | Radius | Change |", "|---|---|---|---|"]
    for c in r["changes"]:
        out.append("| %s%s | %s | %s cm | %s |" % (c["type"].rsplit(".", 1)[-1].split(":")[-1], " (local)" if c.get("local") else "",
                                                 format(c["instances"], ","), c.get("radius", ""), c.get("skipped") or describe(c)))
    return "\n".join(out) + "\n"
