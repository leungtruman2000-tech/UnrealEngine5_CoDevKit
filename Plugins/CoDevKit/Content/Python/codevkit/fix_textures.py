"""CoDevKit texture fix — cap oversized textures and make world textures stream.

Scope: the Texture2D assets a level actually renders with (same collection as the audit), under the budget's
content roots. Two changes, both non-destructive (source pixels are kept; only build settings change):

* **Maximum Texture Size** → the budget's ``textures.max_size.max`` (2048 by default) for textures above it, except
  ``allow_patterns`` (rule) and ``fix.texture_max_size.keep_patterns`` (hero textures seen up close).
* **Never Stream** cleared on power-of-two textures with mips (``textures.non_streaming``).

Assets are changed in place (every level shares them), so each run backs up the ``.uasset`` files, writes a swap
manifest for interleaved benchmarks, and records every old value; ``revert`` restores them from a report.

    codevkit.fix_textures.run("/Game/Maps/City")                         # dry run
    codevkit.fix_textures.run("/Game/Maps/City", dry_run=False)          # apply
    codevkit.fix_textures.revert("<Saved/CoDevKit/Fix/...json>")         # undo
"""

import datetime
import fnmatch
import json
import os
import time

import unreal

from . import assets, budget as budget_mod

UI_GROUPS = {"TEXTUREGROUP_UI", "TEXTUREGROUP_PIXELS2D"}


def _estimate_mb(t, size):
    current = max(t["effective_width"], t["effective_height"])
    if current <= 0:
        return t["memory_mb_estimate"]
    return t["memory_mb_estimate"] * (float(min(size, current)) / current) ** 2


def plan(budget, data):
    """Decide the changes from collected audit data. Returns (changes, totals)."""
    rule = budget_mod.rule(budget, "textures.max_size") or {}
    cfg = budget.get("fix", {}).get("texture_max_size", {})
    cap = int(cfg.get("max", rule.get("max", 2048)))
    keep = list(rule.get("allow_patterns", [])) + list(cfg.get("keep_patterns", []))
    roots = budget.get("scope", {}).get("content_roots", ["/Game"])
    stream_min = (budget_mod.rule(budget, "textures.non_streaming") or {}).get("min_size", 256)

    mode = cfg.get("mode", "fit_budget")
    priority = cfg.get("priority", ["*Roughness*", "*Metal*", "*Specular*", "*AO*", "*Mask*", "*Normal*", "*"])
    limit = (budget_mod.rule(budget, "textures.memory_total") or {}).get("max_mb", 512)
    target = limit * (1.0 - float(cfg.get("headroom", 0.1)))

    tex2d = {p: t for p, t in data.textures.items() if t.get("type") == "Texture2D"}
    total = sum(t["memory_mb_estimate"] for t in tex2d.values())

    def rank(path):
        name = path.rsplit("/", 1)[-1]
        return next((i for i, pat in enumerate(priority) if fnmatch.fnmatch(name, pat)), len(priority))

    # Oversized, in-scope candidates in the order they'd be capped: least visible channel first, then biggest saving.
    candidates = []
    for path, t in tex2d.items():
        in_scope = any(path.startswith(r + "/") for r in roots) and t.get("lod_group") not in UI_GROUPS \
            and not t.get("virtual_texture")
        if in_scope and max(t["effective_width"], t["effective_height"]) > cap:
            candidates.append(path)
    candidates.sort(key=lambda p: (rank(p), -tex2d[p]["memory_mb_estimate"]))
    capped, running = set(), total
    for path in candidates:
        if any(fnmatch.fnmatch(path, p) for p in keep):
            continue
        if mode == "fit_budget" and running <= target:
            break
        capped.add(path)
        running -= tex2d[path]["memory_mb_estimate"] - _estimate_mb(tex2d[path], cap)

    changes = []
    total_before = total_after = 0.0
    for path, t in sorted(tex2d.items()):
        mb = t["memory_mb_estimate"]
        total_before += mb
        change = {"texture": path, "size": "%dx%d" % (t["width"], t["height"]), "mb_before": round(mb, 2), "set": {}, "was": {}}
        in_scope = path in candidates or (any(path.startswith(r + "/") for r in roots) and t.get("lod_group") not in UI_GROUPS)
        if path in capped:
            change["set"]["max_texture_size"] = cap
            change["was"]["max_texture_size"] = t["max_texture_size"]
        elif path in candidates:
            change["kept"] = "matches keep pattern" if any(fnmatch.fnmatch(path, p) for p in keep) else \
                "kept at full size (budget met without it)"
        if in_scope and t["never_stream"] and t["power_of_two"] and t["mip_gen"] != "TMGS_NO_MIPMAPS" \
                and max(t["width"], t["height"]) >= stream_min:
            change["set"]["never_stream"] = False
            change["was"]["never_stream"] = True
        after = _estimate_mb(t, cap) if "max_texture_size" in change["set"] else mb
        total_after += after
        if change["set"] or change.get("kept"):
            change["mb_after"] = round(after, 2)
            changes.append(change)
    return changes, {"cap": cap, "mode": mode, "priority": priority, "target_mb": round(target, 1),
                     "keep_patterns": keep, "mb_before": round(total_before, 1), "mb_after": round(total_after, 1),
                     "budget_mb": limit, "textures": len(tex2d), "oversized": len(candidates)}


def _apply(changes, backup):
    for c in changes:
        if not c["set"]:
            continue
        tex = unreal.load_asset(c["texture"])
        backup.save(c["texture"])
        tex.modify()
        for prop, value in c["set"].items():
            tex.set_editor_property(prop, value)   # PostEditChange rebuilds the platform data
        if not unreal.EditorAssetLibrary.save_loaded_asset(tex, False):
            raise RuntimeError("could not save " + c["texture"])


def run(map_path, dry_run=True, label=None, budget_path=None, out_dir=None):
    from .audit import collect as collect_mod
    started = time.time()
    budget, sources = budget_mod.load(extra_path=budget_path)
    data = collect_mod.collect(budget, map_path=map_path)
    changes, totals = plan(budget, data)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    label = label or "texture_max_size"
    out_dir = out_dir or os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Fix")
    manifest = None
    if not dry_run:
        backup = assets.Backup(os.path.join(out_dir, "Backup", "%s_%s" % (label, stamp)))
        _apply(changes, backup)
        manifest = backup.write_manifest()
    return _report({"fix": "texture_max_size", "label": label, "timestamp": stamp, "dry_run": dry_run, "map": map_path,
                    "budget": {"sources": sources}, "totals": totals, "changes": changes, "swap_manifest": manifest,
                    "duration_s": round(time.time() - started, 1)}, out_dir)


def revert(report_path, dry_run=False, out_dir=None):
    """Restore every value a texture-fix report changed."""
    with open(report_path, encoding="utf-8") as f:
        src = json.load(f)
    restored = []
    for c in src.get("changes", []):
        if not c.get("was"):
            continue
        restored.append({"texture": c["texture"], "set": c["was"], "was": c["set"], "size": c["size"],
                         "mb_before": c.get("mb_after"), "mb_after": c.get("mb_before")})
        if not dry_run:
            tex = unreal.load_asset(c["texture"])
            tex.modify()
            for prop, value in c["was"].items():
                tex.set_editor_property(prop, value)
            unreal.EditorAssetLibrary.save_loaded_asset(tex, False)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = out_dir or os.path.dirname(report_path)
    return _report({"fix": "texture_max_size", "label": src.get("label", "texture_max_size") + "_revert", "timestamp": stamp,
                    "dry_run": dry_run, "revert_of": report_path, "map": src.get("map"), "totals": {}, "changes": restored,
                    "swap_manifest": None, "duration_s": 0}, out_dir)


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
    t = r.get("totals") or {}
    changed = [c for c in r["changes"] if c["set"]]
    out = ["# CoDevKit Fix — texture_max_size (%s%s)\n" % ("revert, " if r.get("revert_of") else "",
                                                          "dry run" if r["dry_run"] else "applied")]
    if t:
        out += ["| | |", "|---|---|",
                "| Map (scope) | %s |" % r["map"],
                "| Cap | %s px (keep: %s) |" % (t["cap"], ", ".join("`%s`" % p for p in t["keep_patterns"]) or "—"),
                "| Mode | %s%s |" % (t.get("mode"), " — cap until ≤ %s MB, in order %s" % (
                    t.get("target_mb"), " → ".join("`%s`" % p for p in t.get("priority", []))) if t.get("mode") == "fit_budget" else ""),
                "| Textures changed | %d of %d (%s above the cap) |" % (len(changed), t["textures"], t.get("oversized")),
                "| Estimated texture memory | %.0f MB → **%.0f MB** (budget %s MB) |" % (t["mb_before"], t["mb_after"], t["budget_mb"]),
                "| Duration | %ss |" % r["duration_s"], ""]
    if r.get("swap_manifest"):
        out.append("Backups + swap manifest: `%s`\n" % r["swap_manifest"])
    out += ["| Texture | Size | Change | MB |", "|---|---|---|---|"]
    for c in r["changes"]:
        what = ", ".join("%s → %s" % (k, v) for k, v in c["set"].items()) or c.get("kept", "")
        out.append("| %s | %s | %s | %s → %s |" % (c["texture"].rsplit("/", 1)[-1].split(".")[0], c["size"], what,
                                                    c.get("mb_before"), c.get("mb_after")))
    return "\n".join(out) + "\n"
