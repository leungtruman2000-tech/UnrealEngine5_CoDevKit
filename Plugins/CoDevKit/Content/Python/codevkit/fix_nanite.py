"""CoDevKit fix — Nanite meshes that render with translucent (or other unsupported) materials.

Nanite only rasterises opaque and masked materials, so a Nanite mesh with a translucent slot doesn't render as
authored (rule ``meshes.nanite_unsupported_material``). There are two valid answers, and which is right is an art
call, so the fix takes an **option**:

* ``nanite_off`` (default, keeps the look): turn Nanite off on the affected meshes so the translucent material renders
  through the regular mesh path. Costs a little for small meshes; meshes over the ``meshes.non_nanite_high_poly``
  limit without LODs are flagged in the plan (generate LODs for them).
* ``masked`` (keeps Nanite, changes the look): move the offending material instances onto a masked variant of their
  master (``<Master>_Masked[_2S]`` — reused if it exists, e.g. from the ``material_overrides`` fix, else created as a
  copy with the blend mode set). Every mesh using those instances becomes masked, Nanite or not.

Assets change in place: backed up first (swap manifest for interleaved benchmarks), every old value recorded,
``revert`` restores them.

    codevkit.fix_nanite.run(None)                                     # dry run on the open level
    codevkit.fix_nanite.run("/Game/Maps/City", dry_run=False, option="nanite_off")
    codevkit.fix_nanite.revert("<report.json>")
"""

import datetime
import json
import os
import time

import unreal

from . import assets, budget as budget_mod

L = unreal.MaterialEditingLibrary
OPTIONS = {
    "nanite_off": "Turn Nanite off on these meshes (keeps the look)",
    "masked": "Switch their materials to masked (keeps Nanite, changes the look)",
}
SUPPORTED = ("BLEND_OPAQUE", "BLEND_MASKED")


def _offenders(data):
    """[(mesh_path, mesh_entry, [(material_path, blend), ...])] for Nanite meshes with unsupported materials."""
    from .audit.rules import _effective_blend, _mesh_base_materials
    out = []
    for path, mesh in sorted(data.meshes.items()):
        if not mesh["nanite"]:
            continue
        bad = [(mpath, _effective_blend(m, base)) for mpath, m, base in _mesh_base_materials(data, mesh)
               if base and _effective_blend(m, base) and _effective_blend(m, base) not in SUPPORTED]
        if bad:
            out.append((path, mesh, bad))
    return out


def _masked_parent(instance):
    """The masked sibling of an instance's master: reuse <Master>_Masked[_2S] (or the same name with Translucent →
    Masked), else plan to create it. Returns (path, exists)."""
    parent = instance.get_editor_property("parent")
    while isinstance(parent, unreal.MaterialInstance):
        parent = parent.get_editor_property("parent")
    folder, name = parent.get_path_name().split(".", 1)[0].rsplit("/", 1)
    two_sided = parent.get_editor_property("two_sided")
    candidates = []
    if "Translucent" in name:
        candidates.append(name.replace("Translucent", "Masked"))
    base_name = name.split("_Translucent")[0]
    candidates.append(base_name + "_Masked" + ("_2S" if two_sided else ""))
    for c in candidates:
        if unreal.EditorAssetLibrary.does_asset_exist(folder + "/" + c):
            return folder + "/" + c, True
    return folder + "/" + candidates[-1], False


def plan(budget, data, option):
    limit = (budget_mod.rule(budget, "meshes.non_nanite_high_poly") or {}).get("max_triangles", 50000)
    changes = []
    for path, mesh, bad in _offenders(data):
        if option == "nanite_off":
            note = ""
            if (mesh["triangles_lod0"] or 0) > limit and mesh["lods"] <= 1:
                note = "%s tris with 1 LOD: generate LODs after this" % format(mesh["triangles_lod0"], ",")
            changes.append({"asset": path, "kind": "mesh", "set": {"nanite": False}, "was": {"nanite": True},
                            "detail": "Nanite off (%s, %s tris)" % (", ".join("%s %s" % (p.rsplit("/", 1)[-1].split(".")[0],
                                      b.replace("BLEND_", "").lower()) for p, b in bad), format(mesh["triangles_lod0"] or 0, ",")),
                            "note": note})
        else:
            for mpath, blend in bad:
                if any(c["asset"] == mpath for c in changes):
                    continue
                mi = unreal.load_asset(mpath)
                if not isinstance(mi, unreal.MaterialInstanceConstant):
                    changes.append({"asset": mpath, "kind": "material", "set": {}, "was": {}, "skipped":
                                    "is a master material: set its blend mode to masked by hand (affects every instance)"})
                    continue
                target, exists = _masked_parent(mi)
                old = mi.get_editor_property("parent").get_path_name().split(".", 1)[0]
                changes.append({"asset": mpath, "kind": "material", "set": {"parent": target}, "was": {"parent": old},
                                "create_parent": None if exists else old,
                                "detail": "%s → %s (%s)" % (old.rsplit("/", 1)[-1], target.rsplit("/", 1)[-1],
                                                            "exists" if exists else "will be created")})
    return changes


def _apply(changes, backup):
    for c in changes:
        if not c.get("set"):
            continue
        obj = unreal.load_asset(c["asset"])
        backup.save(c["asset"])
        obj.modify()
        if c["kind"] == "mesh":
            settings = obj.get_editor_property("nanite_settings")
            settings.set_editor_property("enabled", c["set"]["nanite"])
            obj.set_editor_property("nanite_settings", settings)   # PostEditChange rebuilds render data
        else:
            target = c["set"]["parent"]
            if c.get("create_parent") and not unreal.EditorAssetLibrary.does_asset_exist(target):
                new = unreal.EditorAssetLibrary.duplicate_asset(c["create_parent"], target)
                new.set_editor_property("blend_mode", unreal.BlendMode.BLEND_MASKED)
                L.recompile_material(new)
                unreal.EditorAssetLibrary.save_loaded_asset(new, False)
                c["created"] = target
            L.set_material_instance_parent(obj, unreal.load_asset(target))
            L.update_material_instance(obj)
        if not unreal.EditorAssetLibrary.save_loaded_asset(obj, False):
            raise RuntimeError("could not save " + c["asset"])


def run(map_path=None, dry_run=True, option="nanite_off", label=None, budget_path=None, out_dir=None):
    from .audit import collect as collect_mod
    if option not in OPTIONS:
        raise ValueError("option must be one of %s" % ", ".join(OPTIONS))
    started = time.time()
    budget, sources = budget_mod.load(extra_path=budget_path)
    data = collect_mod.collect(budget, map_path=map_path)
    changes = plan(budget, data, option)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    label = label or "nanite_translucent"
    out_dir = out_dir or os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Fix")
    manifest = None
    if not dry_run:
        backup = assets.Backup(os.path.join(out_dir, "Backup", "%s_%s" % (label, stamp)))
        _apply(changes, backup)
        manifest = backup.write_manifest()
    return _report({"fix": "nanite_translucent", "option": option, "option_text": OPTIONS[option], "label": label,
                    "timestamp": stamp, "dry_run": dry_run, "map": map_path or data.map_path,
                    "budget": {"sources": sources}, "changes": changes, "swap_manifest": manifest,
                    "duration_s": round(time.time() - started, 1)}, out_dir)


def revert(report_path, dry_run=False, out_dir=None):
    with open(report_path, encoding="utf-8") as f:
        src = json.load(f)
    restored = []
    for c in src.get("changes", []):
        if not c.get("was"):
            continue
        restored.append({"asset": c["asset"], "kind": c["kind"], "set": c["was"], "was": c["set"],
                         "detail": "restore " + ", ".join("%s=%s" % kv for kv in c["was"].items())})
        if dry_run:
            continue
        obj = unreal.load_asset(c["asset"])
        obj.modify()
        if c["kind"] == "mesh":
            settings = obj.get_editor_property("nanite_settings")
            settings.set_editor_property("enabled", c["was"]["nanite"])
            obj.set_editor_property("nanite_settings", settings)
        else:
            L.set_material_instance_parent(obj, unreal.load_asset(c["was"]["parent"]))
            L.update_material_instance(obj)
        unreal.EditorAssetLibrary.save_loaded_asset(obj, False)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return _report({"fix": "nanite_translucent", "option": src.get("option"), "option_text": "revert",
                    "label": src.get("label", "nanite_translucent") + "_revert", "timestamp": stamp, "dry_run": dry_run,
                    "revert_of": report_path, "map": src.get("map"), "changes": restored, "swap_manifest": None,
                    "duration_s": 0}, out_dir or os.path.dirname(report_path))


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
    short = lambda p: p.rsplit("/", 1)[-1].split(".")[0]
    out = ["# CoDevKit Fix — nanite_translucent (%s%s)\n" % ("revert, " if r.get("revert_of") else "",
                                                            "dry run" if r["dry_run"] else "applied"),
           "Option: **%s** · level: %s\n" % (r["option_text"], r.get("map"))]
    if r.get("swap_manifest"):
        out.append("Backups + swap manifest: `%s`\n" % r["swap_manifest"])
    out += ["| Asset | Change | Note |", "|---|---|---|"]
    for c in r["changes"]:
        out.append("| %s | %s | %s |" % (short(c["asset"]), c.get("detail", ""), c.get("skipped") or c.get("note", "")))
    return "\n".join(out) + "\n"
