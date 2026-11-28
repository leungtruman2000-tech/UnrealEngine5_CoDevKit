"""CoDevKit fix — replace material-instance base-property overrides with sanctioned child masters.

A material instance can override its master's blend mode, two-sidedness, shading model … ("Override Base Properties").
Each one silently becomes its own shader permutation that nobody owns: it doesn't show up in the master list, budgets
and retrofits don't see it, and a partner artist can't tell from the master that translucent variants exist.

The fix groups the instances a level uses by (parent, overridden values), and for each group:

1. creates (or reuses) one **child master** next to the parent — a copy of the parent with those values baked in,
   named ``<Parent>_<BlendMode>[_2S]`` so it's obvious in the content browser,
2. reparents the instances to it and clears their overrides (all their parameter values are kept),
3. backs up the instance ``.uasset`` files and records the old parent and overrides for ``revert``.

The look must not change — verify with ``ImageDiff.ps1``. Groups that also trip ``meshes.nanite_unsupported_material``
(translucent on a Nanite mesh) are flagged: that needs an art decision (masked, or Nanite off for those meshes).
Note the child is a *copy*: later edits to the parent graph must be repeated in it (or retrofitted with the same
function), which is the price of making the variant explicit.

    codevkit.fix_overrides.run("/Game/Maps/City")                    # dry run
    codevkit.fix_overrides.run("/Game/Maps/City", dry_run=False)     # apply
    codevkit.fix_overrides.revert("<report.json>")
"""

import datetime
import json
import os
import time

import unreal

from . import assets, budget as budget_mod

L = unreal.MaterialEditingLibrary

# MaterialInstanceBasePropertyOverrides flag -> (value field on the overrides struct, property on UMaterial)
OVERRIDES = {
    "override_blend_mode": ("blend_mode", "blend_mode"),
    "override_two_sided": ("two_sided", "two_sided"),
    "override_shading_model": ("shading_model", "shading_model"),
    "override_opacity_mask_clip_value": ("opacity_mask_clip_value", "opacity_mask_clip_value"),
    "override_dithered_lod_transition": ("dithered_lod_transition", "dithered_lod_transition"),
}

BLEND_SHORT = {"BLEND_OPAQUE": "Opaque", "BLEND_MASKED": "Masked", "BLEND_TRANSLUCENT": "Translucent",
               "BLEND_ADDITIVE": "Additive", "BLEND_MODULATE": "Modulate", "BLEND_ALPHA_COMPOSITE": "AlphaComposite",
               "BLEND_ALPHA_HOLDOUT": "AlphaHoldout"}


def _enum(v):
    return str(v).split(".")[-1].split(":")[0].strip("<> ")


def _signature(mi):
    """((flag, value), ...) for the overrides an instance turns on, or () if none / unsupported."""
    ov = mi.get_editor_property("base_property_overrides")
    sig, unsupported = [], []
    for flag in sorted(_flags(ov)):
        if flag in OVERRIDES:
            value = ov.get_editor_property(OVERRIDES[flag][0])
            sig.append((flag, _enum(value) if not isinstance(value, (bool, int, float)) else value))
        else:
            unsupported.append(flag)
    return tuple(sig), unsupported


def _flags(ov):
    # Struct editor properties aren't listed by dir(); read the known flags explicitly (same list as the audit).
    from .audit.collect import _MATERIAL_OVERRIDE_FIELDS
    out = []
    for name in _MATERIAL_OVERRIDE_FIELDS:
        try:
            if bool(ov.get_editor_property(name)):
                out.append(name)
        except Exception:
            pass
    return out


def _child_name(parent, sig):
    vals = dict(sig)
    parts = [parent.get_name()]
    if "override_blend_mode" in vals:
        parts.append(BLEND_SHORT.get(vals["override_blend_mode"], vals["override_blend_mode"].replace("BLEND_", "").title()))
    if vals.get("override_two_sided"):
        parts.append("2S")
    if "override_shading_model" in vals:
        parts.append(str(vals["override_shading_model"]).replace("MSM_", "").title())
    if len(parts) == 1:
        parts.append("Variant")
    return "_".join(parts)


def plan(budget, data, nanite_flags):
    groups = {}
    for path, m in sorted(data.materials.items()):
        if not m.get("base_overrides"):
            continue
        mi = unreal.load_asset(path)
        if not isinstance(mi, unreal.MaterialInstanceConstant):
            continue
        parent = mi.get_editor_property("parent")
        if not isinstance(parent, unreal.Material):
            groups.setdefault(("skip", path), {"skipped": "parent is a material instance (only direct children of masters for now)",
                                               "instances": [path]})
            continue
        sig, unsupported = _signature(mi)
        if unsupported:
            groups.setdefault(("skip", path), {"skipped": "unsupported overrides: " + ", ".join(unsupported), "instances": [path]})
            continue
        key = (parent.get_path_name(), sig)
        g = groups.setdefault(key, {"parent": parent.get_path_name(), "overrides": dict(sig), "instances": [],
                                    "child": parent.get_path_name().rsplit("/", 1)[0] + "/" + _child_name(parent, sig)})
        g["instances"].append(path)
    out = []
    for g in groups.values():
        g["nanite_translucent"] = any(i in nanite_flags for i in g["instances"])
        if g.get("child"):
            g["child"] = g["child"].split(".")[0]
        out.append(g)
    return out


def _nanite_unsupported_instances(budget, data):
    from .audit import rules as rules_mod
    cfg = budget_mod.rule(budget, "meshes.nanite_unsupported_material") or {}
    names = set()
    for f in rules_mod.RULES["meshes.nanite_unsupported_material"](data, cfg) or []:
        for it in f.get("items", []):
            names.add(str(it.get("detail", "")).split(" ")[0])
    return {p for p in data.materials if p.rsplit("/", 1)[-1].split(".")[0] in names}


def _make_child(g):
    if unreal.EditorAssetLibrary.does_asset_exist(g["child"]) or unreal.load_asset(g["child"]):
        child = unreal.load_asset(g["child"])
        created = False
    else:
        child = unreal.EditorAssetLibrary.duplicate_asset(g["parent"].split(".")[0], g["child"])
        if not child:
            raise RuntimeError("could not duplicate %s to %s" % (g["parent"], g["child"]))
        created = True
    ov_struct = unreal.load_asset(g["instances"][0]).get_editor_property("base_property_overrides")
    for flag in g["overrides"]:
        field, prop = OVERRIDES[flag]
        child.set_editor_property(prop, ov_struct.get_editor_property(field))
    L.recompile_material(child)
    unreal.EditorAssetLibrary.save_loaded_asset(child, False)
    return child, created


def _clear_overrides(mi, flags):
    ov = mi.get_editor_property("base_property_overrides")
    for flag in flags:
        ov.set_editor_property(flag, False)
    mi.set_editor_property("base_property_overrides", ov)


def run(map_path, dry_run=True, label=None, budget_path=None, out_dir=None):
    from .audit import collect as collect_mod
    started = time.time()
    budget, sources = budget_mod.load(extra_path=budget_path)
    data = collect_mod.collect(budget, map_path=map_path)
    groups = plan(budget, data, _nanite_unsupported_instances(budget, data))
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    label = label or "material_overrides"
    out_dir = out_dir or os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Fix")
    manifest = None
    if not dry_run:
        backup = assets.Backup(os.path.join(out_dir, "Backup", "%s_%s" % (label, stamp)))
        for g in groups:
            if g.get("skipped"):
                continue
            child, g["child_created"] = _make_child(g)
            g["changed"] = []
            for path in g["instances"]:
                mi = unreal.load_asset(path)
                backup.save(path)
                mi.modify()
                L.set_material_instance_parent(mi, child)
                _clear_overrides(mi, list(g["overrides"]))
                L.update_material_instance(mi)
                unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
                g["changed"].append(path)
        manifest = backup.write_manifest()
    r = {"fix": "material_overrides", "label": label, "timestamp": stamp, "dry_run": dry_run, "map": map_path,
         "budget": {"sources": sources}, "groups": groups, "swap_manifest": manifest,
         "duration_s": round(time.time() - started, 1)}
    return _report(r, out_dir)


def revert(report_path, dry_run=False, out_dir=None):
    """Reparent instances back to their original master and turn their overrides back on (child masters are kept)."""
    with open(report_path, encoding="utf-8") as f:
        src = json.load(f)
    groups = []
    for g in src.get("groups", []):
        if g.get("skipped") or not g.get("changed"):
            continue
        groups.append({"parent": g["child"], "child": g["parent"], "overrides": g["overrides"], "instances": g["changed"],
                       "reverted": not dry_run})
        if dry_run:
            continue
        parent = unreal.load_asset(g["parent"].split(".")[0])
        child = unreal.load_asset(g["child"])
        for path in g["changed"]:
            mi = unreal.load_asset(path)
            mi.modify()
            L.set_material_instance_parent(mi, parent)
            ov = mi.get_editor_property("base_property_overrides")
            for flag in g["overrides"]:
                field, prop = OVERRIDES[flag]
                ov.set_editor_property(flag, True)
                ov.set_editor_property(field, child.get_editor_property(prop))
            mi.set_editor_property("base_property_overrides", ov)
            L.update_material_instance(mi)
            unreal.EditorAssetLibrary.save_loaded_asset(mi, False)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    r = {"fix": "material_overrides", "label": src.get("label", "material_overrides") + "_revert", "timestamp": stamp,
         "dry_run": dry_run, "revert_of": report_path, "map": src.get("map"), "groups": groups, "swap_manifest": None,
         "duration_s": 0}
    return _report(r, out_dir or os.path.dirname(report_path))


def _report(r, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, "%s_%s" % (r["label"], r["timestamp"]))
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(r, f, indent=1, default=str)
    with open(base + ".md", "w", encoding="utf-8") as f:
        f.write(to_markdown(r))
    r["report_paths"] = {"json": base + ".json", "md": base + ".md"}
    return r


def to_markdown(r):
    short = lambda p: p.rsplit("/", 1)[-1].split(".")[0]
    out = ["# CoDevKit Fix — material_overrides (%s%s)\n" % ("revert, " if r.get("revert_of") else "",
                                                            "dry run" if r["dry_run"] else "applied"),
           "Map (scope): %s · %d group(s)\n" % (r.get("map"), len(r["groups"]))]
    if r.get("swap_manifest"):
        out.append("Backups + swap manifest: `%s`\n" % r["swap_manifest"])
    out += ["| Instances | Overrides | → Child master | Note |", "|---|---|---|---|"]
    for g in r["groups"]:
        if g.get("skipped"):
            out.append("| %s | — | — | skipped: %s |" % (", ".join(short(i) for i in g["instances"]), g["skipped"]))
            continue
        ov = ", ".join("%s=%s" % (k.replace("override_", ""), v) for k, v in g["overrides"].items())
        note = []
        if g.get("nanite_translucent"):
            note.append("⚠ translucent on Nanite meshes — art decision: masked, or Nanite off for those meshes")
        if "child_created" in g:
            note.append("created" if g["child_created"] else "reused")
        out.append("| %s | %s | `%s` | %s |" % (", ".join(short(i) for i in g["instances"]), ov, short(g["child"]), "; ".join(note)))
    return "\n".join(out) + "\n"
