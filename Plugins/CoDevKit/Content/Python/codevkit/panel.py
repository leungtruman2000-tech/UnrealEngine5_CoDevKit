"""Back end of the CoDevKit editor panel (Tools > CoDevKit).

Audit the open level, validate selected assets, and run the automatic fixes the findings point to:
preview (dry run) → apply (backed up, re-audited) → undo — all from the panel, no console.

The C++ panel calls these through Python and gets base64 JSON back:
``{"summary": str, "report": path or "", "rows": [{severity, rule, name, path, detail, title, why, fix, auto_fix}],
   "can_undo": bool, "undo_label": str}``.
"""

import base64
import datetime
import json
import os

FIX_NAMES = {
    "instancing": "Instance repeated meshes",
    "empty_actors": "Remove empty actors",
    "texture_max_size": "Fit texture memory to budget",
    "material_overrides": "Child masters for material overrides",
    "nanite_translucent": "Translucent materials on Nanite meshes",
    "lights": "Light mobility and draw distances",
    "legacy_lighting": "Remove baked-lighting volumes",
    "decals": "Fade out decals that never fade",
    "foliage": "Foliage cull, shadow, wind and collision settings",
    "default_materials": "Fill mesh slots showing the default grid material",
    "material_usage": "Usage flags (instancing, Nanite) on masters",
}
# Fixes where the right answer is an art call: the confirmation offers these choices (first = recommended).
FIX_CHOICES = {
    "nanite_translucent": [
        {"id": "nanite_off", "label": "Nanite off for these meshes (recommended: keeps the look)"},
        {"id": "masked", "label": "Switch their materials to masked (keeps Nanite, changes the look)"},
    ],
}
# Fixes that change the level are written to a copy (<Map>_CDK) which then stays open; asset fixes change shared
# assets in place (backed up, revertible from their report).
LEVEL_FIXES = {"instancing", "empty_actors", "lights", "legacy_lighting", "decals"}
SCENE_STEPS = ("lights", "legacy_lighting", "decals")


def _b64(obj):
    return base64.b64encode(json.dumps(obj).encode("utf-8")).decode("ascii")


def _guard(fn):
    def wrapper(*a, **k):
        try:
            return _b64(fn(*a, **k))
        except Exception as e:  # surface errors in the panel instead of the log only
            return _b64({"summary": "CoDevKit error: %r" % e, "report": "", "rows": []})
    return wrapper


@_guard
def audit_open_level():
    from . import audit
    return _undo_state(_audit_result(audit.run(label="panel")))


def _audit_result(r):
    rows = []
    for f in r["findings"]:
        base = {"severity": f["severity"], "rule": f["rule"], "title": f["title"], "why": f.get("why", ""),
                "fix": f.get("fix", ""), "auto_fix": f.get("auto_fix") or ""}
        if f.get("items"):
            for it in f["items"]:
                rows.append(dict(base, name=it.get("name", ""), path=it.get("path", ""), detail=it.get("detail", "")))
        else:
            rows.append(dict(base, name="(level)", path="", detail=f.get("summary", "")))
    s = r["summary"]
    return {"summary": "%s: %d errors, %d warnings, %d info · %s actors, %s primitives, %.0f MB textures (%.1fs)" % (
                r["map"].rsplit("/", 1)[-1], s["errors"], s["warnings"], s["info"], format(s["actors"], ","),
                format(s["primitive_components"], ","), s["texture_mb_estimate"], s["duration_s"]),
            "report": r.get("report_paths", {}).get("html", ""), "rows": rows}


@_guard
def validate_selected():
    import unreal
    from . import validate
    assets = unreal.EditorUtilityLibrary.get_selected_assets() or []
    rows, checked = [], 0
    for a in assets:
        if not isinstance(a, (unreal.Texture2D, unreal.StaticMesh, unreal.MaterialInterface)):
            continue
        checked += 1
        for f in validate.asset(a):
            rows.append({"severity": f["severity"], "rule": f["rule"], "title": f["title"], "name": a.get_name(),
                         "path": a.get_path_name(), "detail": f["detail"], "why": f["why"], "fix": f["fix"],
                         "auto_fix": f.get("auto_fix") or ""})
    errors = sum(1 for r in rows if r["severity"] == "error")
    warnings = sum(1 for r in rows if r["severity"] == "warning")
    msg = "Select textures, meshes or materials in the Content Browser first." if not checked else \
        "%d selected assets checked: %d errors, %d warnings" % (checked, errors, warnings)
    return {"summary": msg, "report": "", "rows": rows}


# ----------------------------------------------------------------------------------------------- fixes


def _open_level():
    import unreal
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    return world.get_path_name().split(".", 1)[0] if world else None


def _history_path():
    from . import budget as budget_mod
    return os.path.join(budget_mod.project_dir(), "Saved", "CoDevKit", "Fix", "panel_history.json")


def _history():
    try:
        with open(_history_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def _save_history(h):
    os.makedirs(os.path.dirname(_history_path()), exist_ok=True)
    with open(_history_path(), "w", encoding="utf-8") as f:
        json.dump(h[-20:], f, indent=1)


def _undo_state(result):
    h = _history()
    result["can_undo"] = bool(h)
    if h:
        f = h[-1]["fix"]
        name = FIX_NAMES.get(f) or ("Retrofit %s (%s)" % (f.split(":")[2], f.split(":")[1]) if f.startswith("retrofit:") else f)
        result["undo_label"] = "Undo: %s (%s)" % (name, h[-1]["time"])
    else:
        result["undo_label"] = ""
    return result


def _level_target(level):
    """Level fixes never touch the original: apply to <Map>_CDK, or in place if a _CDK copy is already open."""
    return level if level.endswith("_CDK") else level + "_CDK"


def fix_info(fix_id):
    """Text for the panel's confirmation dialog."""
    level = _open_level() or "(no level)"
    name = FIX_NAMES.get(fix_id, fix_id)
    if fix_id in LEVEL_FIXES:
        target = _level_target(level)
        import unreal
        exists = target != level and unreal.EditorAssetLibrary.does_asset_exist(target)
        where = ("The level is changed in place (it is already a CoDevKit copy)." if target == level else
                 "The level and its sublevels are copied to %s (save your changes first); the fix is applied and saved "
                 "there and the copy stays open. The original files are not modified.%s" % (
                     target.rsplit("/", 1)[-1], "\nAn existing copy with that name will be REPLACED." if exists else ""))
    elif fix_id == "foliage":
        where = ("The foliage type assets are changed in place (backed up; Undo restores them). This level's foliage is "
                 "refreshed now: save the level to keep it. Other levels using these types: run this fix there too.")
    else:
        where = "Shared assets are changed in place; every file is backed up first and Undo restores it exactly."
    choices = FIX_CHOICES.get(fix_id, [])
    text = "%s\n\nLevel: %s\n%s" % (name, level.rsplit("/", 1)[-1], where)
    if choices:
        text += "\n\nThis is an art call, so choose:\n  Yes = %s\n  No = %s\n  Cancel = do nothing" % (
            choices[0]["label"], choices[1]["label"])
    else:
        text += "\n\nRun Preview first to see exactly what will change."
    return _b64({"title": "Apply: " + name, "text": text, "choices": choices})


def _plan_rows(fix_id, r):
    """Turn a fix report into panel rows."""
    rows = []
    if fix_id in LEVEL_FIXES:
        inst = r["steps"].get("instancing")
        if inst:
            for m in inst["meshes"]:
                rows.append({"severity": "info", "rule": "instancing", "name": m["mesh"].rsplit("/", 1)[-1].split(".")[0],
                             "path": m["mesh"], "detail": "%d actors → %d instanced component(s)%s" % (
                                 m["actors"], m["cells"] * m["property_variants"], " · Nanite" if m["nanite"] else ""),
                             "title": "Instance repeated meshes", "why": "", "fix": "", "auto_fix": fix_id})
        empty = r["steps"].get("empty_actors")
        if empty:
            rows.append({"severity": "info", "rule": "empty_actors", "name": "%d actors" % empty["empty_actors"], "path": "",
                         "detail": ", ".join(empty.get("examples", [])[:8]), "title": "Remove empty actors",
                         "why": empty.get("note", ""), "fix": "", "auto_fix": fix_id})
        for key in SCENE_STEPS:
            step = r["steps"].get(key)
            if not step:
                continue
            for c in step["changes"]:
                rows.append({"severity": "info", "rule": key, "name": c["actor"], "path": "",
                             "detail": "%s: %s" % (c["component"], ", ".join("%s %s → %s" % (k, c["was"].get(k, ""), v)
                                                                            for k, v in c["set"].items())),
                             "title": FIX_NAMES[key], "why": "", "fix": "", "auto_fix": fix_id})
            for s in step.get("skipped", []):
                rows.append({"severity": "note", "rule": key, "name": "skipped", "path": "", "detail": s,
                             "title": FIX_NAMES[key], "why": "", "fix": "", "auto_fix": fix_id})
    elif fix_id == "material_usage":
        for c in r["changes"]:
            rows.append({"severity": "info", "rule": fix_id, "name": c["material"].rsplit("/", 1)[-1].split(".")[0],
                         "path": c["material"].split(".", 1)[0],
                         "detail": "%s copies → %s" % (c.get("copies", ""), ", ".join(c["set"])),
                         "title": FIX_NAMES[fix_id], "why": "", "fix": "", "auto_fix": fix_id})
    elif fix_id == "default_materials":
        from .fix_slots import short
        for c in r["changes"]:
            rows.append({"severity": "note" if c.get("skipped") else "info", "rule": fix_id,
                         "name": short(c["mesh"]), "path": c["mesh"].split(".", 1)[0],
                         "detail": "slot %d '%s': %s → %s · %s" % (c["index"], c["slot"], short(c["was"]), short(c["set"]),
                                                                  c.get("skipped") or c.get("why")),
                         "title": FIX_NAMES[fix_id], "why": "", "fix": "", "auto_fix": fix_id})
    elif fix_id == "foliage":
        from .fix_foliage import describe
        for c in r["changes"]:
            rows.append({"severity": "note" if c.get("skipped") else "info", "rule": "foliage",
                         "name": c["type"].rsplit("/", 1)[-1].split(".")[0], "path": c["type"].split(".", 1)[0],
                         "detail": "%s instances, %s cm: %s" % (format(c["instances"], ","), c.get("radius", ""),
                                                                 c.get("skipped") or describe(c)),
                         "title": FIX_NAMES[fix_id], "why": "", "fix": "", "auto_fix": fix_id})
    elif fix_id == "texture_max_size":
        for c in r["changes"]:
            what = ", ".join("%s → %s" % (k, v) for k, v in c["set"].items()) or c.get("kept", "")
            rows.append({"severity": "info" if c["set"] else "note", "rule": "texture_max_size",
                         "name": c["texture"].rsplit("/", 1)[-1].split(".")[0], "path": c["texture"],
                         "detail": "%s: %s (%s → %s MB)" % (c["size"], what, c.get("mb_before"), c.get("mb_after")),
                         "title": "Fit texture memory to budget", "why": "", "fix": "", "auto_fix": fix_id})
    elif fix_id == "nanite_translucent":
        for c in r["changes"]:
            rows.append({"severity": "info", "rule": "nanite_translucent", "name": c["asset"].rsplit("/", 1)[-1].split(".")[0],
                         "path": c["asset"], "detail": c.get("detail") or c.get("skipped", ""),
                         "title": r["option_text"], "why": c.get("note", ""), "fix": "", "auto_fix": fix_id})
    elif fix_id == "material_overrides":
        for g in r["groups"]:
            for inst in g["instances"]:
                note = g.get("skipped") or ("→ %s (%s)" % (g["child"].rsplit("/", 1)[-1], ", ".join(
                    "%s=%s" % (k.replace("override_", ""), v) for k, v in g["overrides"].items())))
                if g.get("nanite_translucent"):
                    note += " · translucent on Nanite: art decision"
                rows.append({"severity": "info", "rule": "material_overrides", "name": inst.rsplit("/", 1)[-1].split(".")[0],
                             "path": inst, "detail": note, "title": "Child masters for material overrides",
                             "why": "", "fix": "", "auto_fix": fix_id})
    return rows


def _fix_summary(fix_id, r, dry_run):
    verb = "Preview" if dry_run else "Applied"
    if fix_id in LEVEL_FIXES:
        inst = r["steps"].get("instancing") or {}
        empty = r["steps"].get("empty_actors") or {}
        parts = []
        if inst:
            parts.append("%s actors → %s instanced components" % (format(inst.get("instanced_actors", 0), ","), inst.get("groups", 0)))
        if empty:
            parts.append("%d empty actors removed%s" % (empty.get("empty_actors", 0), " (more once instanced)" if dry_run and inst else ""))
        lights = r["steps"].get("lights")
        if lights:
            parts.append("%d lights → Movable, draw distance on %d" % (lights["movable"], lights["draw_distance"]))
        for key in ("legacy_lighting", "decals"):
            if r["steps"].get(key):
                parts.append("%d %s" % (r["steps"][key]["changed"], "volumes removed" if key == "legacy_lighting" else "decals fade"))
        tail = "" if dry_run else " · saved as %s" % (r.get("saved") or "").rsplit("/", 1)[-1]
        return "%s — %s: %s%s" % (verb, FIX_NAMES[fix_id], "; ".join(parts) or "nothing to do", tail)
    if fix_id == "texture_max_size":
        t = r["totals"]
        n = sum(1 for c in r["changes"] if c["set"])
        return "%s — %s: %d textures, estimated %.0f → %.0f MB (budget %s MB)" % (verb, FIX_NAMES[fix_id], n, t["mb_before"], t["mb_after"], t["budget_mb"])
    if fix_id == "nanite_translucent":
        n = sum(1 for c in r["changes"] if c.get("set"))
        return "%s — %s: %s on %d asset(s)" % (verb, FIX_NAMES[fix_id], r["option_text"], n)
    if fix_id == "material_usage":
        return "%s — %s: %d master(s)" % (verb, FIX_NAMES[fix_id], len(r["changes"]))
    if fix_id == "default_materials":
        n = sum(1 for c in r["changes"] if not c.get("skipped"))
        return "%s — %s: %d of %d slots" % (verb, FIX_NAMES[fix_id], n, len(r["changes"]))
    if fix_id == "foliage":
        t = r["totals"]
        return "%s — %s: %d foliage types (%s instances)%s" % (verb, FIX_NAMES[fix_id], t["changed_types"],
                                                              format(t["changed_instances"], ","),
                                                              "" if dry_run else " · save the level to keep its refreshed foliage")
    groups = [g for g in r["groups"] if not g.get("skipped")]
    return "%s — %s: %d instances → %d child master(s)" % (verb, FIX_NAMES[fix_id], sum(len(g["instances"]) for g in groups), len(groups))


def _changed(fix_id, r):
    if fix_id in LEVEL_FIXES:
        inst = r["steps"].get("instancing") or {}
        empty = r["steps"].get("empty_actors") or {}
        return bool(inst.get("instanced_actors") or empty.get("empty_actors")
                    or any((r["steps"].get(k) or {}).get("changed") for k in SCENE_STEPS))
    if fix_id == "foliage":
        return bool(r["totals"].get("changed_types"))
    if fix_id == "default_materials":
        return any(not c.get("skipped") for c in r["changes"])
    if fix_id == "material_usage":
        return bool(r["changes"])
    if fix_id == "material_overrides":
        return any(g.get("changed") for g in r["groups"])
    return any(c.get("set") for c in r["changes"])


def _run_fix(fix_id, dry_run, option=None):
    import unreal
    from . import fix, fix_nanite, fix_overrides, fix_textures
    if fix_id == "nanite_translucent":
        return fix_nanite.run(None, dry_run=dry_run, option=option or "nanite_off", label="panel_" + fix_id)
    level = _open_level()
    if fix_id in LEVEL_FIXES:
        target = _level_target(level)
        # A real apply first copies the level and its sublevels to <name>_CDK and opens the copy; the fix then runs and
        # is saved there, so the original files are never written.
        return fix.run(fix_id, map_path=None, out_map=None if target == level else target, dry_run=dry_run,
                       overwrite=True, label="panel_" + fix_id)
    if fix_id == "foliage":
        from . import fix_foliage
        return fix_foliage.run(None, dry_run=dry_run, label="panel_" + fix_id)
    if fix_id == "default_materials":
        from . import fix_slots
        return fix_slots.run(None, dry_run=dry_run, label="panel_" + fix_id)
    if fix_id == "material_usage":
        from . import fix_usage
        return fix_usage.run(None, dry_run=dry_run, label="panel_" + fix_id)
    mod = fix_textures if fix_id == "texture_max_size" else fix_overrides
    return mod.run(None, dry_run=dry_run, label="panel_" + fix_id)


@_guard
def preview_fix(fix_id):
    import unreal
    if fix_id not in FIX_NAMES:
        return _undo_state({"summary": "No automatic fix for this finding.", "report": "", "rows": []})
    with unreal.ScopedSlowTask(1, "CoDevKit: previewing %s…" % FIX_NAMES[fix_id]) as task:
        task.make_dialog()
        r = _run_fix(fix_id, dry_run=True)
        rows = _plan_rows(fix_id, r)
        for choice in FIX_CHOICES.get(fix_id, [])[1:]:   # show the alternatives too
            rows += _plan_rows(fix_id, _run_fix(fix_id, dry_run=True, option=choice["id"]))
    summary = _fix_summary(fix_id, r, True) + " — nothing changed yet."
    if FIX_CHOICES.get(fix_id):
        summary += " The list shows every option; Apply asks which one."
    return _undo_state({"summary": summary, "report": r["report_paths"]["md"], "rows": rows})


@_guard
def apply_fix(fix_id, option=None):
    import unreal
    from . import audit
    if fix_id not in FIX_NAMES:
        return _undo_state({"summary": "No automatic fix for this finding.", "report": "", "rows": []})
    with unreal.ScopedSlowTask(3, "CoDevKit: %s…" % FIX_NAMES[fix_id]) as task:
        task.make_dialog()
        task.enter_progress_frame(1, "Auditing before…")
        before = audit.run(label="panel_before", write=False)["summary"]
        task.enter_progress_frame(1, "Applying %s…" % FIX_NAMES[fix_id])
        source = _open_level()
        r = _run_fix(fix_id, dry_run=False, option=option)
        task.enter_progress_frame(1, "Auditing after…")
        after = audit.run(label="panel_after")
    if _changed(fix_id, r):   # a run that changed nothing gets no undo step
        h = _history()
        h.append({"fix": fix_id, "option": option, "time": datetime.datetime.now().strftime("%H:%M"),
                  "report": r["report_paths"]["json"], "source_level": source, "level": _open_level()})
        _save_history(h)
    else:
        res = _audit_result(after)
        res["summary"] = "%s: nothing to change — %s" % (FIX_NAMES[fix_id], res["summary"])
        return _undo_state(res)
    a = after["summary"]
    res = _audit_result(after)
    res["summary"] = "%s · audit: errors %d → %d, warnings %d → %d" % (
        _fix_summary(fix_id, r, False), before["errors"], a["errors"], before["warnings"], a["warnings"])
    return _undo_state(res)


@_guard
def undo_last():
    import unreal
    from . import fix_overrides, fix_textures
    h = _history()
    if not h:
        return _undo_state({"summary": "Nothing to undo.", "report": "", "rows": []})
    last = h.pop()
    if last["fix"].startswith("retrofit:"):
        from . import retrofit
        _, action, feature = last["fix"].split(":")
        with unreal.ScopedSlowTask(1, "CoDevKit: undoing %s %s…" % (action, feature)) as task:
            task.make_dialog()
            r = retrofit.run(feature, materials=last["materials"], dry_run=False, revert=(action == "apply"),
                             label="panel_undo_%s_%s" % (action, feature))
        msg = "Undo — %s %s on %d master(s)." % ("removed" if action == "apply" else "re-applied", feature,
                                                 sum(r["summary"].values()))
    elif last["fix"] in LEVEL_FIXES:
        # The original level was never modified: reopen it. The _CDK copy is kept (delete it in the Content Browser if unwanted).
        msg = "Undo — reopened the original level %s; the fixed copy %s was kept." % (
            last["source_level"].rsplit("/", 1)[-1], last["level"].rsplit("/", 1)[-1])
        if last["source_level"] != last["level"]:
            unreal.EditorLoadingAndSavingUtils.load_map(last["source_level"])
        else:
            msg = "Undo — this fix changed a CoDevKit copy in place; use Edit › Undo History, or reopen the original level."
    else:
        from . import fix_foliage, fix_nanite, fix_slots, fix_usage
        mod = {"texture_max_size": fix_textures, "nanite_translucent": fix_nanite, "foliage": fix_foliage,
               "default_materials": fix_slots, "material_usage": fix_usage}.get(last["fix"], fix_overrides)
        with unreal.ScopedSlowTask(1, "CoDevKit: undoing %s…" % FIX_NAMES[last["fix"]]) as task:
            task.make_dialog()
            mod.revert(last["report"], dry_run=False)
        msg = "Undo — %s reverted from its backup record." % FIX_NAMES[last["fix"]]
    _save_history(h)
    return _undo_state({"summary": msg + " Run Audit to see the current state.", "report": "", "rows": []})


@_guard
def state():
    return _undo_state({"summary": "", "report": "", "rows": []})


# ----------------------------------------------------------------------------------------------- retrofit


RETROFIT_HELP = {
    "weather": "Wetness, puddles, snow, rain ripples; sheltered spots stay dry (rain mask).",
    "age": "Sun fade, grime, streaks, moss, rust, dust, ash; one Age slider.",
}


def _retrofit_rows(r):
    rows = []
    for m in r["materials"]:
        status = m["status"]
        sev = {"would retrofit": "info", "retrofitted": "info", "reverted": "info"}.get(status, "note")
        detail = status if not m.get("reason") else "%s: %s" % (status, m["reason"])
        if m.get("children") != "" and m.get("children") is not None:
            detail += " · %s material instances" % m["children"]
        rows.append({"severity": sev, "rule": "retrofit:" + r["feature"], "name": m["material"].rsplit("/", 1)[-1].split(".")[0],
                     "path": m["material"], "detail": detail, "title": "Retrofit " + r["feature"],
                     "why": RETROFIT_HELP.get(r["feature"], ""), "fix": "", "auto_fix": ""})
    return rows


@_guard
def retrofit_preview(feature):
    import unreal
    from . import retrofit
    with unreal.ScopedSlowTask(1, "CoDevKit: checking masters for %s…" % feature) as task:
        task.make_dialog()
        r = retrofit.run(feature, dry_run=True, label="panel_rf_preview_" + feature)
    s = r["summary"]
    return _undo_state({"summary": "Preview — retrofit %s on the masters this level uses: %s — nothing changed yet. %s" % (
        feature, ", ".join("%s %d" % kv for kv in s.items()) or "no masters found", RETROFIT_HELP.get(feature, "")),
        "report": r["report_paths"]["md"], "rows": _retrofit_rows(r)})


def retrofit_info(feature, action):
    from . import retrofit
    level = (_open_level() or "").rsplit("/", 1)[-1]
    if action == "apply":
        text = ("Retrofit '%s' into the master materials %s uses.\n\n%s\n\nEach master gets one function node; nothing "
                "else in its graph changes. Files are backed up first; Undo last fix (or Remove) takes it out again.\n"
                "Shader compilation for the affected materials follows (a few minutes on a big level)."
                % (feature, level, RETROFIT_HELP.get(feature, "")))
    else:
        text = ("Remove '%s' from the master materials %s uses.\n\nThe function node is taken out and the original "
                "connections are restored; other features stay. Undo last fix re-applies it." % (feature, level))
    return _b64({"title": "%s retrofit: %s" % ("Apply" if action == "apply" else "Remove", feature), "text": text})


@_guard
def retrofit_apply(feature, remove=False):
    import unreal
    from . import retrofit
    action = "remove" if remove else "apply"
    with unreal.ScopedSlowTask(1, "CoDevKit: %s %s…" % ("removing" if remove else "applying", feature)) as task:
        task.make_dialog()
        r = retrofit.run(feature, dry_run=False, revert=remove, label="panel_rf_%s_%s" % (action, feature))
    changed = [m["material"] for m in r["materials"] if m["status"] in ("retrofitted", "reverted")]
    if changed:
        h = _history()
        h.append({"fix": "retrofit:%s:%s" % (action, feature), "time": __import__("datetime").datetime.now().strftime("%H:%M"),
                  "report": r["report_paths"]["json"], "materials": changed, "source_level": _open_level(),
                  "level": _open_level()})
        _save_history(h)
    msg = "%s %s: %d master(s) changed%s." % ("Removed" if remove else "Applied", feature, len(changed),
                                              "" if changed else " (nothing to do)")
    if not remove and changed:
        msg += " Shaders are compiling; add a Weather Controller to drive it."
    return _undo_state({"summary": msg, "report": r["report_paths"]["md"], "rows": _retrofit_rows(r)})


@_guard
def add_weather_controller():
    import unreal
    sub = unreal.get_editor_subsystem(unreal.EditorActorSubsystem)
    existing = [a for a in sub.get_all_level_actors() if a.get_class().get_name() == "CoDevKitWeatherController"]
    if existing:
        ctl = existing[0]
        msg = "This level already has a Weather Controller — selected it; its sliders are in the Details panel."
    else:
        ues = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem)
        loc, rot = ues.get_level_viewport_camera_info()
        world = ues.get_editor_world()
        # Put it on the ground under the camera (its height is used as ground level for the splash band).
        hit = unreal.SystemLibrary.line_trace_single(world, loc, loc - unreal.Vector(0, 0, 100000),
                                                     unreal.TraceTypeQuery.ECC_VISIBILITY, False, [], unreal.DrawDebugTrace.NONE, True)
        ground = [v for v in hit.to_tuple() if isinstance(v, unreal.Vector)][0] if hit else loc
        ctl = sub.spawn_actor_from_class(unreal.load_class(None, "/Script/CoDevKit.CoDevKitWeatherController"), ground)
        msg = "Added a Weather Controller on the ground under the camera and selected it — set its sliders in the Details panel."
    sub.set_selected_level_actors([ctl])
    return _undo_state({"summary": msg, "report": "", "rows": []})
