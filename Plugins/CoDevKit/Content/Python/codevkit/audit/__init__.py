"""CoDevKit Audit — check a level and the assets it uses against the project budget.

Editor / MCP::

    import codevkit
    result = codevkit.audit.run()                                   # open level
    result = codevkit.audit.run("/Game/Maps/City", label="baseline")
    print(result["report_paths"]["html"])

Headless (CI) — see ``Scripts/RunAudit.ps1``.

Returns the full result dict and writes ``<Project>/Saved/CoDevKit/Audit/<label>_<timestamp>.{json,md,html}``.
"""

import datetime
import os
import time

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}


def run(map_path=None, label="audit", budget_path=None, out_dir=None, write=True):
    import unreal
    from .. import budget as budget_mod, report
    from . import collect, rules, rules_scene

    started = time.time()
    budget, sources = budget_mod.load(extra_path=budget_path)
    data = collect.collect(budget, map_path=map_path)

    findings = []
    skipped = []
    for rule_id, fn in list(rules.RULES.items()) + list(rules_scene.RULES.items()):
        cfg = budget_mod.rule(budget, rule_id)
        if cfg is None:
            skipped.append(rule_id)
            continue
        if rule_id.startswith("foliage."):   # the foliage rules report exactly what the foliage fix would change
            cfg = dict(cfg, _fix=budget.get("fix", {}).get("foliage", {}))
        try:
            findings.extend(fn(data, cfg))
        except Exception as e:  # a broken rule must not hide the others
            findings.append({"rule": rule_id, "severity": "error", "title": "Rule failed: %s" % rule_id,
                             "summary": repr(e), "items": [], "items_total": 0, "why": "", "fix": "Report this as a CoDevKit bug.",
                             "value": None, "limit": None, "count": None, "auto_fix": None})
    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f["severity"], 9), -(f.get("value") or f.get("count") or 0)))

    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in SEVERITY_ORDER}
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    result = {
        "schema": 1,
        "tool": "CoDevKit Audit",
        "label": label,
        "timestamp": stamp,
        "project": unreal.SystemLibrary.get_game_name(),
        "engine": unreal.SystemLibrary.get_engine_version(),
        "map": data.map_path,
        "interactive": data.interactive,
        "budget": {"name": budget.get("name"), "sources": sources},
        "summary": {
            "errors": counts["error"], "warnings": counts["warning"], "info": counts["info"],
            "actors": data.actor_count,
            "primitive_components": data.primitive_components,
            "static_mesh_actors": sum(data.mesh_actor_counts.values()),
            "unique_meshes": len(data.meshes),
            "materials": len(data.materials),
            "textures": len([t for t in data.textures.values() if t.get("type") == "Texture2D"]),
            "texture_mb_estimate": round(sum(t.get("memory_mb_estimate", 0) for t in data.textures.values()), 1),
            "duration_s": round(time.time() - started, 1),
        },
        "findings": findings,
        "skipped_rules": skipped,
        "data": data.to_json(),
    }

    if write:
        out_dir = out_dir or os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Audit")
        result["report_paths"] = report.write_all(result, out_dir, "%s_%s" % (label, stamp))
    return result
