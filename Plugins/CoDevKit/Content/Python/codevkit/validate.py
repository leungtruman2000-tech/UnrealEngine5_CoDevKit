"""CoDevKit Validate — the audit's asset rules, per asset: on save (Data Validation), on demand, and in CI.

One rule set: this module builds the same facts the level audit collects, but for a single asset (a texture, a
static mesh with its materials, a material or material instance), runs the audit's own asset rules
(``meshes.*``, ``materials.*``, ``textures.*`` except level-wide totals), and keeps the findings about that asset.
Thresholds, severities and the "why" all come from the project budget, so a validation message and an audit
finding always agree.

Where it runs:
* **Editor, on save / Validate Assets / submit** — ``UCoDevKitValidator`` (C++, a Data Validation validator) calls
  :func:`asset_b64` for every texture, static mesh and material in the budget's content roots.
* **CI** — ``Scripts/RunCI.ps1`` → ``cli.py validate`` → :func:`run`, which validates every asset under the given
  paths and writes JSON, Markdown and JUnit XML (for Jenkins/GitLab/TeamCity/GitHub test reports).

    import codevkit
    codevkit.validate.asset("/Game/Textures/T_Wall_D")      # -> list of findings
    codevkit.validate.run(["/Game/Environment"], label="ci")
"""

import base64
import datetime
import json
import os
import time
from xml.sax.saxutils import escape, quoteattr

import unreal

from . import budget as budget_mod
from .audit import collect as collect_mod, rules as rules_mod

# Level-wide or editor-only rules don't apply to one asset.
EXCLUDED_RULES = {"textures.memory_total", "materials.instruction_count"}
ASSET_RULE_PREFIXES = ("meshes.", "materials.", "textures.")
ASSET_CLASSES = ("Texture2D", "StaticMesh", "Material", "MaterialInstanceConstant")

_budget_cache = {"key": None, "budget": None}


def _budget():
    """Effective budget, reloaded when any budget file changes (artists edit it while the editor runs)."""
    paths = [budget_mod.default_budget_path()]
    proj = budget_mod.project_budget_path()
    if os.path.isfile(proj):
        paths.append(proj)
    key = tuple((p, os.path.getmtime(p)) for p in paths)
    if key != _budget_cache["key"]:
        _budget_cache["budget"], _ = budget_mod.load()
        _budget_cache["key"] = key
    return _budget_cache["budget"]


def in_scope(path, budget=None):
    return budget_mod.path_in_scope(budget or _budget(), path)


def _facts(obj):
    """AuditData holding just ``obj`` (and the materials/textures it needs for the rules to evaluate it)."""
    data = collect_mod.AuditData()
    data.interactive = False
    path = obj.get_path_name()
    if isinstance(obj, unreal.Texture2D):
        collect_mod._collect_texture(data, path, None)
    elif isinstance(obj, unreal.StaticMesh):
        nanite = obj.get_editor_property("nanite_settings").get_editor_property("enabled")
        try:
            tris = obj.get_num_triangles(0)
        except Exception:
            tris = None
        slots = [s.material_interface.get_path_name() for s in obj.static_materials if s.material_interface]
        data.meshes[path] = {"nanite": bool(nanite), "triangles_lod0": tris, "lods": obj.get_num_lods(),
                             "materials": slots, "actor_copies": 0}
        for m in slots:
            collect_mod._collect_material(data, unreal.load_asset(m))
    elif isinstance(obj, unreal.MaterialInterface):
        collect_mod._collect_material(data, obj)
    return data


def asset(asset_or_path):
    """Findings for one asset: ``[{"rule", "severity", "title", "detail", "why", "fix", "auto_fix"}]``."""
    obj = unreal.load_asset(asset_or_path) if isinstance(asset_or_path, str) else asset_or_path
    if obj is None:
        return []
    path = obj.get_path_name()
    budget = _budget()
    if not in_scope(path, budget):
        return []
    data = _facts(obj)
    out = []
    for rule_id, fn in rules_mod.RULES.items():
        if rule_id in EXCLUDED_RULES or not rule_id.startswith(ASSET_RULE_PREFIXES):
            continue
        cfg = budget_mod.rule(budget, rule_id)
        if cfg is None:
            continue
        try:
            found = fn(data, cfg)
        except Exception as e:  # a broken rule must not block saving
            out.append({"rule": rule_id, "severity": "warning", "title": "CoDevKit rule failed", "detail": repr(e),
                        "why": "", "fix": "Report this as a CoDevKit bug.", "auto_fix": None})
            continue
        for f in found:
            for item in f.get("items", []):
                if item.get("path") == path:
                    out.append({"rule": rule_id, "severity": f["severity"], "title": f["title"].split(" ", 1)[-1]
                                if f["title"][:1].isdigit() else f["title"], "detail": item.get("detail", ""),
                                "why": f.get("why", ""), "fix": f.get("fix", ""), "auto_fix": f.get("auto_fix")})
    return out


def message(f):
    """One-line message for the Message Log / Data Validation output."""
    text = "[CoDevKit %s] %s" % (f["rule"], f["detail"] or f["title"])
    if f.get("why"):
        text += " — Why: " + f["why"]
    if f.get("fix"):
        text += " — Fix: " + f["fix"]
    if f.get("auto_fix"):
        text += " (automatic: RunFix.ps1 -Fix %s)" % f["auto_fix"]
    return text


def asset_b64(path):
    """Entry point for the C++ validator: base64 JSON ``[{"severity", "message"}]`` (safe through Python repr)."""
    try:
        res = [{"severity": f["severity"], "message": message(f)} for f in asset(path)]
    except Exception as e:
        res = [{"severity": "warning", "message": "[CoDevKit] validation error: %r" % e}]
    return base64.b64encode(json.dumps(res).encode("utf-8")).decode("ascii")


# --------------------------------------------------------------------------------------------- CI


def list_assets(paths):
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    out = []
    for root in paths:
        reg.scan_paths_synchronous([root], True)
        for a in reg.get_assets_by_path(root, recursive=True):
            cls = str(a.asset_class_path.asset_name)
            if cls in ASSET_CLASSES:
                out.append((str(a.package_name) + "." + str(a.asset_name), cls))
    return sorted(set(out))


def run(paths=None, label="validate", out_dir=None, fail_on="error"):
    """Validate every texture, mesh and material under ``paths``; write JSON, Markdown and JUnit XML."""
    started = time.time()
    budget = _budget()
    paths = paths or budget.get("scope", {}).get("content_roots", ["/Game"])
    results = []
    for path, cls in list_assets(paths):
        if not in_scope(path, budget):
            continue
        try:
            findings = asset(path)
        except Exception as e:
            findings = [{"rule": "codevkit", "severity": "error", "title": "validation crashed", "detail": repr(e),
                         "why": "", "fix": "", "auto_fix": None}]
        results.append({"asset": path, "class": cls, "findings": findings})
    counts = {s: sum(1 for r in results for f in r["findings"] if f["severity"] == s) for s in ("error", "warning", "info")}
    failing = {"error": ("error",), "warning": ("error", "warning"), "never": ()}[fail_on]
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    r = {"schema": 1, "tool": "CoDevKit Validate", "label": label, "timestamp": stamp, "paths": paths,
         "fail_on": fail_on, "assets": len(results), "counts": counts,
         "failed": any(f["severity"] in failing for x in results for f in x["findings"]),
         "results": [x for x in results if x["findings"]], "duration_s": round(time.time() - started, 1)}
    out_dir = out_dir or os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Validate")
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.join(out_dir, "%s_%s" % (label, stamp))
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(r, f, indent=1)
    with open(base + ".md", "w", encoding="utf-8") as f:
        f.write(to_markdown(r))
    with open(base + ".junit.xml", "w", encoding="utf-8") as f:
        f.write(to_junit(r, results, failing))
    r["report_paths"] = {"json": base + ".json", "md": base + ".md", "junit": base + ".junit.xml"}
    return r


def to_markdown(r):
    c = r["counts"]
    out = ["# CoDevKit Validate — %s" % r["label"], "",
           "%d assets under %s · **%d errors, %d warnings** · %s · %ss" % (
               r["assets"], ", ".join(r["paths"]), c["error"], c["warning"], "FAILED" if r["failed"] else "passed",
               r["duration_s"]), "",
           "| Asset | Severity | Rule | Detail |", "|---|---|---|---|"]
    for x in sorted(r["results"], key=lambda x: (min(0 if f["severity"] == "error" else 1 for f in x["findings"]), x["asset"])):
        for f in x["findings"]:
            out.append("| %s | %s | `%s` | %s |" % (x["asset"].split(".")[0], f["severity"], f["rule"], f["detail"]))
    return "\n".join(out) + "\n"


def to_junit(r, results, failing):
    """One test case per (asset, rule) checked; failures = findings at or above ``fail_on``."""
    cases, failures = [], 0
    for x in results:
        name = x["asset"].split(".")[0]
        if not x["findings"]:
            cases.append('  <testcase classname=%s name=%s/>' % (quoteattr(x["class"]), quoteattr(name)))
            continue
        for f in x["findings"]:
            tc = '  <testcase classname=%s name=%s>' % (quoteattr(x["class"]), quoteattr("%s [%s]" % (name, f["rule"])))
            body = escape(message(f))
            if f["severity"] in failing:
                failures += 1
                tc += '<failure message=%s type=%s>%s</failure>' % (quoteattr(f["detail"] or f["title"]),
                                                                     quoteattr(f["severity"]), body)
            else:
                tc += '<system-out>%s: %s</system-out>' % (escape(f["severity"]), body)
            cases.append(tc + '</testcase>')
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<testsuites>\n<testsuite name=%s tests="%d" failures="%d" time="%s">\n'
            % (quoteattr("CoDevKit " + r["label"]), len(cases), failures, r["duration_s"])
            + "\n".join(cases) + "\n</testsuite>\n</testsuites>\n")
