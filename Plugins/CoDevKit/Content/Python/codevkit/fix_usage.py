"""CoDevKit material-usage fix — the usage flags (instanced meshes, Nanite) a level's masters need in game.

A material needs a usage flag per kind of geometry it renders on. The editor sets missing flags on the fly, so a level
looks right while you work, but a standalone game or a cooked build can't compile them and renders the **default
grid material** instead ("missing usage flag InstancedStaticMeshes! Default Material will be used in game").

Found on Abandoned City: after the instancing fix turned curb-stone actors into instanced components, the curbs
rendered as the grey checker in game. The instancing fix now calls :func:`ensure` for everything it instanced, and
``materials.missing_ism_usage`` reports levels instanced by someone else.

Base materials are shared assets: changed in place, backed up, revertible.
"""

import datetime
import json
import os
import time

import unreal

from . import assets, budget as budget_mod

FLAG = "used_with_instanced_static_meshes"
NANITE_FLAG = "used_with_nanite"
LABELS = {FLAG: "Used with Instanced Static Meshes", NANITE_FLAG: "Used with Nanite"}


def _world():
    return unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()


def needed_flags(component):
    """Usage flags a static mesh component's materials need: instancing for ISM/HISM, Nanite for Nanite meshes."""
    flags = []
    if isinstance(component, unreal.InstancedStaticMeshComponent):
        flags.append(FLAG)
    mesh = component.static_mesh
    if mesh and mesh.get_editor_property("nanite_settings").get_editor_property("enabled"):
        flags.append(NANITE_FLAG)
    return flags


def missing_in_level():
    """``{(base material path, flag): copies}`` for flags the open level needs but the base material lacks."""
    out = {}
    for a in unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors():
        for c in a.get_components_by_class(unreal.StaticMeshComponent):
            if not c.static_mesh:
                continue
            flags = needed_flags(c)
            if not flags:
                continue
            n = c.get_instance_count() if isinstance(c, unreal.InstancedStaticMeshComponent) else 1
            for m in c.get_materials():
                base = m.get_base_material() if m else None
                if not base or base.get_path_name().startswith("/Engine/"):
                    continue
                for f in flags:
                    if not base.get_editor_property(f):
                        key = (base.get_path_name(), f)
                        out[key] = out.get(key, 0) + n
    return out


def ensure(backup=None, dry_run=False):
    """Set every missing usage flag the open level needs. Returns the changes."""
    changes = []
    for (path, flag), copies in sorted(missing_in_level().items()):
        changes.append({"material": path, "flag": flag, "copies": copies, "set": {flag: True}, "was": {flag: False}})
        if dry_run:
            continue
        mat = unreal.load_asset(path)
        if backup:
            backup.save(path)
        mat.modify()
        mat.set_editor_property(flag, True)
        if not unreal.EditorAssetLibrary.save_loaded_asset(mat, False):
            raise RuntimeError("could not save " + path)
    return changes


def run(map_path, dry_run=True, label=None, budget_path=None, out_dir=None):
    started = time.time()
    budget, sources = budget_mod.load(extra_path=budget_path)
    if map_path:
        unreal.EditorLoadingAndSavingUtils.load_map(map_path)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    label = label or "material_usage"
    out_dir = out_dir or os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Fix")
    backup = None if dry_run else assets.Backup(os.path.join(out_dir, "Backup", "%s_%s" % (label, stamp)))
    changes = ensure(backup, dry_run)
    manifest = backup.write_manifest() if backup else None
    return _report({"fix": "material_usage", "label": label, "timestamp": stamp, "dry_run": dry_run,
                    "map": _world().get_path_name().split(".", 1)[0], "budget": {"sources": sources},
                    "changes": changes, "swap_manifest": manifest, "duration_s": round(time.time() - started, 1)}, out_dir)


def revert(report_path, dry_run=False, out_dir=None):
    with open(report_path, encoding="utf-8") as f:
        src = json.load(f)
    restored = []
    for c in src.get("changes", []):
        restored.append(dict(c, set=c["was"], was=c["set"]))
        if not dry_run:
            mat = unreal.load_asset(c["material"])
            mat.modify()
            for flag, value in c["was"].items():
                mat.set_editor_property(flag, bool(value))
            unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return _report({"fix": "material_usage", "label": src.get("label", "material_usage") + "_revert", "timestamp": stamp,
                    "dry_run": dry_run, "revert_of": report_path, "map": src.get("map"), "changes": restored,
                    "swap_manifest": None, "duration_s": 0}, out_dir or os.path.dirname(report_path))


def _report(r, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, "%s_%s" % (r["label"], r["timestamp"]))
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(r, f, indent=1)
    with open(base + ".md", "w", encoding="utf-8") as f:
        f.write(to_markdown(r))
    r["report_paths"] = {"json": base + ".json", "md": base + ".md"}
    return r


def to_markdown(r):
    out = ["# CoDevKit Fix — material_usage (%s%s)\n" % ("revert, " if r.get("revert_of") else "", "dry run" if r["dry_run"] else "applied"),
           "Map: %s · base materials: **%d**\n" % (r["map"], len(r["changes"]))]
    if r.get("swap_manifest"):
        out.append("Backups + swap manifest: `%s`\n" % r["swap_manifest"])
    out += ["| Base material | Copies needing it | Change |", "|---|---|---|"]
    for c in r["changes"]:
        for flag, value in c["set"].items():
            out.append("| %s | %s | %s → %s |" % (c["material"].rsplit("/", 1)[-1].split(".")[0], c.get("copies", ""),
                                                LABELS.get(flag, flag), value))
    return "\n".join(out) + "\n"
