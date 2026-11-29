"""CoDevKit default-material fix — fill mesh slots that render the engine's checker grid.

Scope: the static meshes a level uses whose slots are empty or hold an engine default material
(``meshes.default_material``). For each slot the intended material is taken from evidence in the asset itself:

1. **A material named like the slot** (import keeps the material's name as the slot name: slot ``MI_Road_1`` →
   ``MI_Road_1``). If several exist, the one sharing the longest folder path with the mesh (same pack) wins.
2. **A near-identically named slot on the same mesh that has a material** (import typos: ``ParaphetBuilding`` empty,
   ``ParapethBuilding`` → ``MI_Tileable_Concrete``), similarity ≥ ``fix.default_materials.min_similarity``.

Anything else is listed, never guessed. Meshes are shared assets: changed in place, backed up, revertible.

    codevkit.fix_slots.run("/Game/Maps/City")                    # dry run
    codevkit.fix_slots.run("/Game/Maps/City", dry_run=False)     # apply
    codevkit.fix_slots.revert("<Saved/CoDevKit/Fix/...json>")
"""

import datetime
import difflib
import json
import os
import time

import unreal

from . import assets, budget as budget_mod


def _common_prefix(a, b):
    n = 0
    for x, y in zip(a.split("/"), b.split("/")):
        if x != y:
            break
        n += 1
    return n


def _materials_named(name, registry, cache):
    key = name.lower()
    if key not in cache:
        f = unreal.ARFilter(class_paths=[unreal.TopLevelAssetPath("/Script/Engine", c) for c in
                                         ("Material", "MaterialInstanceConstant")], recursive_classes=True)
        cache.update({"__all__": cache.get("__all__") or registry.get_assets(f)})
        cache[key] = [str(a.package_name) + "." + str(a.asset_name) for a in cache["__all__"]
                      if str(a.asset_name).lower() == key]
    return cache[key]


def plan(budget, data):
    cfg = budget.get("fix", {}).get("default_materials", {})
    min_sim = float(cfg.get("min_similarity", 0.85))
    registry = unreal.AssetRegistryHelpers.get_asset_registry()
    cache, changes = {}, []
    for path, m in sorted(data.meshes.items()):
        if not m.get("default_slots"):
            continue
        mesh = unreal.load_asset(path)
        slots = list(mesh.static_materials)
        for s in m["default_slots"]:
            c = {"mesh": path, "index": s["index"], "slot": s["slot"], "placed": s.get("showing", m.get("placed", 0)),
                 "was": s["material"], "set": None, "why": None}
            # 1. a material asset named like the slot (same pack preferred)
            named = _materials_named(s["slot"], registry, cache)
            if named:
                named.sort(key=lambda p: -_common_prefix(p, path))
                c["set"], c["why"] = named[0], "material named like the slot" + (" (%d candidates, nearest folder)" % len(named) if len(named) > 1 else "")
            else:
                # 2. a near-identical slot name on the same mesh that has a real material
                best = None
                for j, o in enumerate(slots):
                    if j == s["index"] or o.material_interface is None or o.material_interface.get_path_name().startswith("/Engine/"):
                        continue
                    r = difflib.SequenceMatcher(None, s["slot"].lower(), str(o.material_slot_name).lower()).ratio()
                    if r >= min_sim and (best is None or r > best[0]):
                        best = (r, j, o)
                if best:
                    c["set"] = best[2].material_interface.get_path_name()
                    c["why"] = "same material as slot %d '%s' (name %.0f%% similar)" % (best[1], best[2].material_slot_name, best[0] * 100)
            if not c["set"]:
                c["skipped"] = "no material named like the slot and no similar slot: assign by hand"
            elif not budget_mod.path_in_scope(budget, path.split(".", 1)[0]):
                c["skipped"] = "mesh outside the budget's content roots"
            changes.append(c)
    return changes


def _apply(changes, key, backup=None):
    done = set()
    for c in changes:
        if c.get("skipped"):
            continue
        mesh = unreal.load_asset(c["mesh"])
        if backup:
            backup.save(c["mesh"])
        mesh.modify()
        target = c[key]
        mesh.set_material(c["index"], unreal.load_asset(target) if target else None)
        done.add(c["mesh"])
    for p in done:
        if not unreal.EditorAssetLibrary.save_asset(p.split(".", 1)[0], False):
            raise RuntimeError("could not save " + p)
    return sorted(done)


def run(map_path, dry_run=True, label=None, budget_path=None, out_dir=None):
    from .audit import collect as collect_mod
    started = time.time()
    budget, sources = budget_mod.load(extra_path=budget_path)
    data = collect_mod.collect(budget, map_path=map_path)
    changes = plan(budget, data)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    label = label or "default_materials"
    out_dir = out_dir or os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Fix")
    manifest = None
    if not dry_run:
        backup = assets.Backup(os.path.join(out_dir, "Backup", "%s_%s" % (label, stamp)))
        if _apply(changes, "set", backup):
            manifest = backup.write_manifest()
    return _report({"fix": "default_materials", "label": label, "timestamp": stamp, "dry_run": dry_run,
                    "map": data.map_path, "budget": {"sources": sources}, "changes": changes,
                    "swap_manifest": manifest, "duration_s": round(time.time() - started, 1)}, out_dir)


def revert(report_path, dry_run=False, out_dir=None):
    with open(report_path, encoding="utf-8") as f:
        src = json.load(f)
    restored = [dict(c, set=c["was"], was=c["set"]) for c in src.get("changes", []) if not c.get("skipped")]
    if not dry_run:
        _apply(restored, "set")
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return _report({"fix": "default_materials", "label": src.get("label", "default_materials") + "_revert",
                    "timestamp": stamp, "dry_run": dry_run, "revert_of": report_path, "map": src.get("map"),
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


def short(p):
    return p.rsplit("/", 1)[-1].split(".")[0] if p else "none"


def to_markdown(r):
    n = sum(1 for c in r["changes"] if not c.get("skipped"))
    out = ["# CoDevKit Fix — default_materials (%s%s)\n" % ("revert, " if r.get("revert_of") else "", "dry run" if r["dry_run"] else "applied"),
           "Map (scope): %s · slots filled: **%d** of %d\n" % (r["map"], n, len(r["changes"]))]
    if r.get("swap_manifest"):
        out.append("Backups + swap manifest: `%s`\n" % r["swap_manifest"])
    out += ["| Mesh | Slot | Placed | Change | Evidence |", "|---|---|---|---|---|"]
    for c in r["changes"]:
        out.append("| %s | %d `%s` | %s | %s → %s | %s |" % (short(c["mesh"]), c["index"], c["slot"], c.get("placed", ""),
                                                          short(c["was"]), short(c["set"]), c.get("skipped") or c.get("why") or ""))
    return "\n".join(out) + "\n"
