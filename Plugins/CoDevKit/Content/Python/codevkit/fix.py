"""CoDevKit Fix — safe, previewable content fixes.

Every fix:
* has a **dry run** that reports exactly what would change,
* by default writes to a **copy of the map** (``<Map>_CDK``) so the original is untouched and the two can be
  benchmarked interleaved (``RunBenchmark.ps1 -Map <orig> -AltMap <copy>``) and audited side by side,
* runs as an **editor transaction** (Ctrl+Z in an interactive editor),
* writes a JSON + Markdown report to ``<Project>/Saved/CoDevKit/Fix``.

Fixes
-----
instance_repeated_meshes   repeated StaticMeshActors → instanced static mesh components (C++: UCoDevKitInstancing)
remove_empty_actors        passive actors (scene/billboard only) with no attached children

Editor::

    import codevkit
    codevkit.fix.run("instancing", "/Game/Maps/City", dry_run=True)
    codevkit.fix.run("instancing", "/Game/Maps/City", out_map="/Game/Maps/City_CDK", dry_run=False)
"""

import datetime
import json
import os
import time

import unreal

from . import assets, budget as budget_mod

_PASSIVE_COMPONENTS = {"SceneComponent", "BillboardComponent", "ArrowComponent"}
from .audit.collect import is_leftover_candidate  # one rule for audit and fix


def _world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def _package(path):
    return path.split(".", 1)[0]


def _sublevel_copy_path(sub_pkg, out_map):
    return "%s/%s_CDK" % (out_map.rsplit("/", 1)[0], sub_pkg.rsplit("/", 1)[-1])


def level_packages(world=None):
    """Package names of every level loaded in the world (persistent first, then streaming sublevels)."""
    world = world or _world()
    return [l.get_outermost().get_name() for l in unreal.EditorLevelUtils.get_levels(world)]


def make_level_copy(map_path, out_map, overwrite=False):
    """Copy a level **and its streaming sublevels** (``<Sub>_CDK`` next to ``out_map``), point the copy at the
    sublevel copies, and open it. Fixes then change only copies — a "save as" of the persistent level alone would
    leave every actor in a sublevel unsaved (or, saved, change the partner's original sublevel)."""
    eal = unreal.EditorAssetLibrary
    if eal.does_asset_exist(out_map) and not overwrite:
        raise RuntimeError("%s already exists (pass overwrite=True / --overwrite)" % out_map)
    dirty = [str(p.get_name()) for p in (unreal.EditorLoadingAndSavingUtils.get_dirty_map_packages() or [])]
    if map_path in dirty:
        raise RuntimeError("%s has unsaved changes: save it first (the copy is made from the saved files)" % map_path)
    if not unreal.EditorLoadingAndSavingUtils.load_map(map_path):
        raise RuntimeError("Could not load map " + map_path)
    subs = [s for s in unreal.CoDevKitEditorLibrary.get_streaming_level_packages(_world()) if s]
    copies = [_sublevel_copy_path(s, out_map) for s in subs]
    unreal.EditorLoadingAndSavingUtils.new_blank_map(False)   # release the levels before duplicating them
    for src, dst in [(map_path, out_map)] + list(zip(subs, copies)):
        if eal.does_asset_exist(dst) and not eal.delete_asset(dst):
            raise RuntimeError("Could not replace the existing copy %s (is it open or referenced?). Delete it in the "
                               "Content Browser, or pass another out_map." % dst)
        if not eal.duplicate_asset(src, dst):
            raise RuntimeError("Could not copy %s to %s" % (src, dst))
        if not eal.save_asset(dst, False):   # duplicate_asset only creates it in memory
            raise RuntimeError("Could not save the copy " + dst)
    unreal.EditorLoadingAndSavingUtils.load_map(out_map)
    if subs:
        unreal.CoDevKitEditorLibrary.retarget_streaming_levels(_world(), subs, copies)
        unreal.EditorLoadingAndSavingUtils.save_map(_world(), out_map)
        unreal.EditorLoadingAndSavingUtils.load_map(out_map)      # reopen: now streams the copies
        loaded = set(level_packages())
        missing = [c for c in copies if c not in loaded]
        if missing:
            raise RuntimeError("The copy %s doesn't load its sublevel copies %s; nothing was changed" % (out_map, missing))
    return {"source": map_path, "copy": out_map, "sublevels": dict(zip(subs, copies))}


def save_levels(target, allow_originals=False, backup=None):
    """Save the open persistent level and every dirty sublevel. Unless ``allow_originals``, only CoDevKit copies
    (``*_CDK``) are written; changes in any other level are reported, not saved. With ``allow_originals`` a
    :class:`codevkit.assets.Backup` is required: every level file is copied before it is overwritten."""
    if allow_originals and backup is None:
        raise ValueError("save_levels(allow_originals=True) needs a backup")
    world = _world()
    if backup is not None:
        for pkg in level_packages(world):
            backup.save(pkg)
    persistent = _package(world.get_path_name())
    saved, refused = [], []
    if not unreal.EditorLoadingAndSavingUtils.save_map(world, target):
        raise RuntimeError("Saving %s failed" % target)
    saved.append(target)
    dirty = {str(p.get_name()): p for p in (unreal.EditorLoadingAndSavingUtils.get_dirty_map_packages() or [])}
    for level in unreal.EditorLevelUtils.get_levels(world):
        pkg = level.get_outermost()
        name = pkg.get_name()
        if name in (persistent, target) or name not in dirty:
            continue
        if not allow_originals and not name.endswith("_CDK"):
            refused.append(name)
            continue
        if unreal.EditorLoadingAndSavingUtils.save_packages([pkg], True):
            saved.append(name)
    return {"saved": saved, "not_saved": refused}


def prepare_map(map_path, out_map=None, overwrite=False):
    """Load ``map_path``. With ``out_map`` the fixed level is later *saved as* ``out_map`` (the source is never
    saved), which also overwrites an existing copy cleanly — duplicating onto an existing map asset fails."""
    if out_map and unreal.EditorAssetLibrary.does_asset_exist(out_map) and not overwrite:
        raise RuntimeError("%s already exists (pass overwrite=True / --overwrite)" % out_map)
    if not unreal.EditorLoadingAndSavingUtils.load_map(map_path):
        raise RuntimeError("Could not load map " + map_path)
    return out_map or map_path


def instance_repeated_meshes(budget, dry_run=True):
    """Run the C++ instancing fix on the open level. Returns its report dict."""
    rule = budget_mod.rule(budget, "level.repeated_mesh_actors") or {}
    fix_cfg = budget.get("fix", {}).get("instancing", {})
    opts = unreal.CoDevKitInstancingOptions()
    opts.min_copies = int(fix_cfg.get("min_copies", rule.get("min_copies", 50)))
    opts.cell_size = float(fix_cfg.get("cell_size", 5000.0))
    opts.dry_run = bool(dry_run)
    opts.ignore_tag = budget.get("scope", {}).get("ignore_actor_tag", "CoDevKit:Ignore")
    opts.folder = fix_cfg.get("folder", "CoDevKit/Instanced")
    return json.loads(unreal.CoDevKitInstancing.instance_repeated_meshes(opts))


def remove_empty_actors(budget, dry_run=True, max_examples=20):
    """Delete passive actors (only scene/billboard/arrow components) that have no attached children."""
    ignore_tag = budget.get("scope", {}).get("ignore_actor_tag", "CoDevKit:Ignore")
    sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)

    def find():
        out = []
        for actor in sub.get_all_level_actors():
            cls = actor.get_class().get_name()
            if not is_leftover_candidate(cls) or any(str(t) == ignore_tag for t in actor.tags):
                continue
            comps = {c.get_class().get_name() for c in actor.get_components_by_class(unreal.ActorComponent)}
            if comps <= _PASSIVE_COMPONENTS and not actor.get_attached_actors():
                out.append(actor)
        return out

    # Nested grouping hierarchies empty out level by level: repeat until nothing is left (bounded).
    removed, examples, passes = 0, [], 0
    targets = find()
    while targets and passes < 20:
        passes += 1
        removed += len(targets)
        examples += [a.get_actor_label() for a in targets[:max_examples - len(examples)]] if len(examples) < max_examples else []
        if dry_run:
            break
        sub.destroy_actors(targets)
        targets = find()
    return {"dry_run": dry_run, "empty_actors": removed, "passes": passes, "examples": examples}


FIXES = {
    "instancing": "Instance repeated meshes, then remove grouping actors left empty",
    "empty_actors": "Remove empty actors",
    "lights": "Light mobility to match the project (no baked lighting) and draw distances from radius",
    "legacy_lighting": "Remove baked-lighting-only volumes (static lighting is disabled)",
    "decals": "Fade out decals that never fade",
}


def run(fix, map_path=None, out_map=None, dry_run=True, overwrite=False, label=None, budget_path=None, out_dir=None):
    """Run a fix and write its report. ``fix`` is one of :data:`FIXES`."""
    if fix not in FIXES:
        raise ValueError("Unknown fix %r; choose from %s" % (fix, ", ".join(FIXES)))
    started = time.time()
    budget, sources = budget_mod.load(extra_path=budget_path)
    source = map_path or _package(_world().get_path_name())
    copy = None
    if out_map and not dry_run and out_map != source:
        copy = make_level_copy(source, out_map, overwrite)   # opens the copy (with copied sublevels)
        target = out_map
    else:
        if map_path:
            prepare_map(map_path)
        target = source

    actors_before = len(unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors())
    steps = {}
    if fix == "instancing":
        steps["instancing"] = instance_repeated_meshes(budget, dry_run)
        # Instanced components need "Used with Instanced Static Meshes" on their masters, or a standalone game / cooked
        # build renders them with the default grid material (the editor hides this by setting the flag on the fly).
        from . import fix_usage
        stamp0 = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        if dry_run:
            need = set()
            for m in steps["instancing"].get("meshes", []):
                mesh = unreal.load_asset(m["mesh"])
                for s in (mesh.static_materials if mesh else []):
                    base = s.material_interface.get_base_material() if s.material_interface else None
                    if base and not base.get_editor_property(fix_usage.FLAG) and not base.get_path_name().startswith("/Engine/"):
                        need.add(base.get_path_name())
            steps["material_usage"] = {"changed": len(need), "changes": [{"material": p} for p in sorted(need)], "dry_run": True}
        else:
            backup = assets.Backup(os.path.join(out_dir or os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Fix"),
                                                "Backup", "%s_usage_%s" % (label or fix, stamp0)))
            ch = fix_usage.ensure(backup)
            steps["material_usage"] = {"changed": len(ch), "changes": ch, "swap_manifest": backup.write_manifest()}
        # Grouping parents only become empty once their children are gone, so a dry run can't count them yet.
        steps["empty_actors"] = remove_empty_actors(budget, dry_run)
        if dry_run:
            steps["empty_actors"]["note"] = "counted before instancing; more grouping actors become empty once children are instanced"
    elif fix == "empty_actors":
        steps["empty_actors"] = remove_empty_actors(budget, dry_run)
    else:
        from . import fix_scene
        steps[fix] = fix_scene.STEPS[fix](budget, dry_run)
    actors_after = len(unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors())

    saved, levels = None, None
    if not dry_run:
        levels = save_levels(target)
        saved = target if target in levels["saved"] else None
        if not saved:
            raise RuntimeError("Fix applied but saving %s failed" % target)

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    result = {
        "schema": 1, "tool": "CoDevKit Fix", "fix": fix, "description": FIXES[fix],
        "label": label or fix, "timestamp": stamp, "dry_run": dry_run,
        "source_map": source, "target_map": target, "saved": saved,
        "level_copy": copy, "levels_saved": levels,
        "budget": {"sources": sources},
        "actors_before": actors_before, "actors_after": actors_after if not dry_run else None,
        "steps": steps, "duration_s": round(time.time() - started, 1),
    }
    out_dir = out_dir or os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Fix")
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, "%s_%s" % (result["label"], stamp))
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    with open(base + ".md", "w", encoding="utf-8") as f:
        f.write(to_markdown(result))
    result["report_paths"] = {"json": base + ".json", "md": base + ".md"}
    return result


def to_markdown(r):
    out = ["# CoDevKit Fix — %s (%s)\n" % (r["fix"], "dry run" if r["dry_run"] else "applied"),
           "| | |\n|---|---|",
           "| Source map | %s |" % r["source_map"],
           "| Target map | %s |" % r["target_map"],
           "| Saved | %s |" % (r["saved"] or "—"),
           "| Sublevels copied | %s |" % (", ".join("%s → %s" % (a.rsplit("/", 1)[-1], b.rsplit("/", 1)[-1])
                                                    for a, b in (r.get("level_copy") or {}).get("sublevels", {}).items()) or "—"),
           "| Not saved (not a copy) | %s |" % (", ".join((r.get("levels_saved") or {}).get("not_saved", [])) or "—"),
           "| Actors before → after | %s → %s |" % (r["actors_before"], r["actors_after"] if r["actors_after"] is not None else "(dry run)"),
           "| Duration | %ss |\n" % r["duration_s"]]
    inst = r["steps"].get("instancing")
    if inst:
        out.append("## Instancing\n")
        out.append("- Eligible StaticMeshActors: **%s**" % inst["eligible_actors"])
        out.append("- %s: **%s** into **%s** components in **%s** actors (%s cells of %s cm, min %s copies)" % (
            "Would instance" if r["dry_run"] else "Instanced", inst["instanced_actors"], inst["groups"],
            inst["cells"], inst["cells"], int(inst["cell_size"]), inst["min_copies"]))
        if not r["dry_run"]:
            out.append("- Component types: **%s** Nanite ISM, **%s** HISM (Nanite mesh with a translucent material, or non-Nanite)" % (
                inst.get("nanite_ism_components", "?"), inst.get("fallback_hism_components", "?")))
        if inst.get("skipped"):
            out.append("\n| Skipped because | Actors |\n|---|---|")
            for reason, n in sorted(inst["skipped"].items(), key=lambda kv: -kv[1]):
                out.append("| %s | %s |" % (reason, n))
        out.append("\n| Mesh | Actors | Cells | Property variants | Nanite |\n|---|---|---|---|---|")
        for m in inst["meshes"][:30]:
            out.append("| %s | %s | %s | %s | %s |" % (m["mesh"].rsplit("/", 1)[-1].split(".")[0], m["actors"], m["cells"],
                                                     m["property_variants"], "yes" if m["nanite"] else "no"))
        if len(inst["meshes"]) > 30:
            out.append("\n*… %d more meshes in the JSON.*" % (len(inst["meshes"]) - 30))
        out.append("\nPer-actor properties preserved (grouping key + copied): %s\n" % ", ".join("`%s`" % p for p in inst["copied_properties"]))
    empty = r["steps"].get("empty_actors")
    if empty:
        out.append("## Empty actors\n")
        out.append("- %s: **%s**%s" % ("Would remove" if r["dry_run"] else "Removed", empty["empty_actors"],
                                       " (%s)" % empty["note"] if empty.get("note") else ""))
        if empty.get("examples"):
            out.append("- Examples: %s" % ", ".join(empty["examples"]))
    usage = r["steps"].get("material_usage")
    if usage:
        out.append("## Material usage (Used with Instanced Static Meshes)\n")
        out.append("- %s: **%d** base material(s)%s" % ("Would set" if r["dry_run"] else "Set", usage["changed"],
                                                        " — backups: `%s`" % usage["swap_manifest"] if usage.get("swap_manifest") else ""))
        for c in usage["changes"][:40]:
            out.append("  - %s" % c["material"].rsplit("/", 1)[-1].split(".")[0])
        out.append("")
    for key in ("lights", "legacy_lighting", "decals"):
        step = r["steps"].get(key)
        if not step:
            continue
        out.append("## %s\n" % FIXES[key])
        out.append("- %s: **%d**" % ("Would change" if r["dry_run"] else "Changed", step["changed"]))
        if key == "lights":
            out.append("- Mobility → Movable: %d (static lighting %s) · draw distance set: %d of %d local lights%s" % (
                step["movable"], "allowed" if step["static_lighting_allowed"] else "disabled", step["draw_distance"],
                step["local_lights"], "" if step["distance_applied"] else " (below the rule's light count: not applied)"))
        for s in step.get("skipped", [])[:30]:
            out.append("- Skipped: %s" % s)
        if step["changes"]:
            out.append("\n| Actor | Component | Change |\n|---|---|---|")
            for c in step["changes"][:200]:
                out.append("| %s | %s | %s |" % (c["actor"], c["component"], ", ".join(
                    "%s %s → %s" % (k, c["was"].get(k, ""), v) for k, v in c["set"].items())))
            if step["changed"] > 200:
                out.append("\n*… %d more in the JSON.*" % (step["changed"] - 200))
        out.append("")
    return "\n".join(out) + "\n"
