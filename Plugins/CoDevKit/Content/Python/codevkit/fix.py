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

from . import budget as budget_mod

_PASSIVE_COMPONENTS = {"SceneComponent", "BillboardComponent", "ArrowComponent"}
from .audit.collect import _EMPTY_EXEMPT_CLASSES as _EXEMPT_CLASSES  # one list for audit and fix


def _world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def _package(path):
    return path.split(".", 1)[0]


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
            if cls in _EXEMPT_CLASSES or any(str(t) == ignore_tag for t in actor.tags):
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
}


def run(fix, map_path=None, out_map=None, dry_run=True, overwrite=False, label=None, budget_path=None, out_dir=None):
    """Run a fix and write its report. ``fix`` is one of :data:`FIXES`."""
    if fix not in FIXES:
        raise ValueError("Unknown fix %r; choose from %s" % (fix, ", ".join(FIXES)))
    started = time.time()
    budget, sources = budget_mod.load(extra_path=budget_path)
    if map_path:
        target = prepare_map(map_path, None if dry_run else out_map, overwrite)
    else:
        target = _package(_world().get_path_name())
        if out_map and not dry_run:
            if unreal.EditorAssetLibrary.does_asset_exist(out_map) and not overwrite:
                raise RuntimeError("%s already exists (pass overwrite=True / --overwrite)" % out_map)
            target = out_map

    actors_before = len(unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors())
    steps = {}
    if fix == "instancing":
        steps["instancing"] = instance_repeated_meshes(budget, dry_run)
        # Grouping parents only become empty once their children are gone, so a dry run can't count them yet.
        steps["empty_actors"] = remove_empty_actors(budget, dry_run)
        if dry_run:
            steps["empty_actors"]["note"] = "counted before instancing; more grouping actors become empty once children are instanced"
    elif fix == "empty_actors":
        steps["empty_actors"] = remove_empty_actors(budget, dry_run)
    actors_after = len(unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors())

    saved = None
    if not dry_run:
        world = _world()
        if unreal.EditorLoadingAndSavingUtils.save_map(world, target):
            saved = target
        else:
            raise RuntimeError("Fix applied but saving %s failed" % target)

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    result = {
        "schema": 1, "tool": "CoDevKit Fix", "fix": fix, "description": FIXES[fix],
        "label": label or fix, "timestamp": stamp, "dry_run": dry_run,
        "source_map": map_path or target, "target_map": target, "saved": saved,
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
    return "\n".join(out) + "\n"
