"""Audit rules: pure functions from collected data to findings.

A rule is ``fn(data, cfg) -> list[Finding]`` registered in :data:`RULES` under the id used in the
budget file. ``data`` is a :class:`codevkit.audit.collect.AuditData`; ``cfg`` is the rule's budget
entry (thresholds, severity, ``why``). Rules must not call the engine — add what they need to
``collect.py`` instead. To add a rule: write the function, register it, add defaults to
``Budgets/Default.json``, and document it in ``Docs/Audit.md``.
"""

import fnmatch

MAX_ITEMS = 25  # examples kept per finding


def finding(rule_id, cfg, title, summary, value=None, limit=None, count=None, items=None, fix=None, auto_fix=None):
    return {
        "rule": rule_id,
        "severity": cfg.get("severity", "warning"),
        "title": title,
        "summary": summary,
        "value": value,
        "limit": limit,
        "count": count,
        "items": (items or [])[:MAX_ITEMS],
        "items_total": len(items or []),
        "why": cfg.get("why", ""),
        "fix": fix or "",
        "auto_fix": auto_fix,  # id of a CoDevKit Fix operation that can resolve it, when one exists
    }


def _short(path):
    return path.rsplit("/", 1)[-1].split(".")[0] if path else str(path)


# --- Level ---------------------------------------------------------------------------------------

def repeated_mesh_actors(data, cfg):
    min_copies = cfg.get("min_copies", 50)
    hits = [(p, n) for p, n in data.mesh_actor_counts.items() if n >= min_copies]
    if not hits:
        return []
    hits.sort(key=lambda h: -h[1])
    actors = sum(n for _, n in hits)
    items = [{"name": _short(p), "path": p, "detail": "%d StaticMeshActors" % n,
              "examples": data.mesh_actor_examples.get(p, [])} for p, n in hits]
    return [finding(
        "level.repeated_mesh_actors", cfg,
        "%d meshes placed as %s individual actors" % (len(hits), format(actors, ",")),
        "%d meshes are each placed %d+ times as separate StaticMeshActors (%s actors total, %.0f%% of the level)."
        % (len(hits), min_copies, format(actors, ","), 100.0 * actors / max(1, data.actor_count)),
        value=actors, count=len(hits), items=items,
        fix="Convert to instanced static meshes (one ISM/HISM component per mesh per area/building), or Packed Level Actors for repeated building modules.",
        auto_fix="instancing")]


def empty_actors(data, cfg):
    if not data.empty_actor_count:
        return []
    return [finding(
        "level.empty_actors", cfg,
        "%s empty actors" % format(data.empty_actor_count, ","),
        "Actors with only scene/billboard components and no attached children.",
        value=data.empty_actor_count, count=data.empty_actor_count,
        items=[{"name": label} for label in data.empty_actors],
        fix="Delete them (after checking nothing references them by name).",
        auto_fix="empty_actors")]


def grouping_actors(data, cfg):
    if not data.grouping_actor_count:
        return []
    return [finding(
        "level.grouping_actors", cfg,
        "%s grouping actors" % format(data.grouping_actor_count, ","),
        "Actors with only scene/billboard components whose sole job is parenting other actors "
        "(typical of imported scene hierarchies). Not removable while they have children.",
        value=data.grouping_actor_count, count=data.grouping_actor_count,
        items=[{"name": label} for label in data.grouping_actors],
        fix="After instancing their children they become empty and can be removed; otherwise convert the "
            "hierarchy to outliner folders or Level Instances.")]


def primitive_count(data, cfg):
    limit = cfg.get("max", 10000)
    if data.primitive_components <= limit:
        return []
    return [finding(
        "level.primitive_count", cfg,
        "%s primitive components (budget %s)" % (format(data.primitive_components, ","), format(limit, ",")),
        "The level holds %.1fx the primitive budget." % (data.primitive_components / float(limit)),
        value=data.primitive_components, limit=limit,
        fix="Instance repeated meshes; split into World Partition cells / streaming levels.")]


def actor_count(data, cfg):
    limit = cfg.get("max", 20000)
    if data.actor_count <= limit:
        return []
    top = data.actor_classes.most_common(8)
    return [finding(
        "level.actor_count", cfg,
        "%s actors (budget %s)" % (format(data.actor_count, ","), format(limit, ",")),
        "The level holds %.1fx the actor budget." % (data.actor_count / float(limit)),
        value=data.actor_count, limit=limit,
        items=[{"name": c, "detail": "%s actors" % format(n, ",")} for c, n in top],
        fix="Instance repeated meshes, remove empty actors, use World Partition.")]


# --- Meshes --------------------------------------------------------------------------------------

_PROGRAMMABLE_INPUTS = {"MP_WorldPositionOffset": "World Position Offset", "MP_PixelDepthOffset": "Pixel Depth Offset",
                        "MP_Displacement": "Displacement"}


def _mesh_base_materials(data, mesh):
    for mpath in mesh["materials"]:
        m = data.materials.get(mpath)
        if not m:
            continue
        base = data.materials.get(m.get("base") or mpath)
        yield mpath, m, base


def _effective_blend(m, base):
    """Blend mode actually rendered: the instance override if any, else the base's. Upper-case."""
    return (m.get("blend_mode") or (base or {}).get("blend_mode") or "").upper()


def nanite_programmable_raster(data, cfg):
    items = []
    for path, mesh in data.meshes.items():
        if not mesh["nanite"]:
            continue
        reasons = set()
        for mpath, m, base in _mesh_base_materials(data, mesh):
            if not base:
                continue
            for inp in base.get("connected_inputs", []):
                if inp in _PROGRAMMABLE_INPUTS:
                    reasons.add(_PROGRAMMABLE_INPUTS[inp])
            if _effective_blend(m, base) == "BLEND_MASKED":
                reasons.add("masked (%s)" % _short(mpath))
        if reasons:
            items.append({"name": _short(path), "path": path, "detail": ", ".join(sorted(reasons)),
                          "copies": mesh["actor_copies"]})
    if not items:
        return []
    items.sort(key=lambda i: -i["copies"])
    return [finding(
        "meshes.nanite_programmable_raster", cfg,
        "%d Nanite meshes use the programmable rasteriser" % len(items),
        "Their materials use WPO, pixel depth offset, displacement or masking.",
        count=len(items), items=items,
        fix="Remove the feature where it isn't visible, or limit it with distance-based WPO disable / a non-WPO material for distant instances.")]


def nanite_unsupported_material(data, cfg):
    items = []
    for path, mesh in data.meshes.items():
        if not mesh["nanite"]:
            continue
        for mpath, m, base in _mesh_base_materials(data, mesh):
            if not base:
                continue
            blend = _effective_blend(m, base)
            if blend and blend not in ("BLEND_OPAQUE", "BLEND_MASKED"):
                items.append({"name": _short(path), "path": path,
                              "detail": "%s (%s)" % (_short(mpath), blend.replace("BLEND_", "").lower()),
                              "copies": mesh["actor_copies"]})
    if not items:
        return []
    items.sort(key=lambda i: -i["copies"])
    return [finding(
        "meshes.nanite_unsupported_material", cfg,
        "%d Nanite meshes use translucent/unsupported materials" % len({i['path'] for i in items}),
        "Nanite renders only opaque and masked materials.",
        count=len(items), items=items,
        fix="Disable Nanite on these meshes (with LODs), or switch the material to masked/opaque.",
        auto_fix="nanite_translucent")]


def default_material(data, cfg):
    items = []
    for path, mesh in data.meshes.items():
        for s in mesh.get("default_slots", []):
            items.append({"name": _short(path), "path": path, "placed": s.get("showing", mesh.get("placed", 0)),
                          "detail": "slot %d '%s' → %s, shown on %d placed cop%s" % (
                              s["index"], s["slot"], _short(s["material"]) if s["material"] else "no material",
                              s.get("showing", 0), "y" if s.get("showing") == 1 else "ies")})
    if not items:
        return []
    items.sort(key=lambda i: -i["placed"])
    return [finding(
        "meshes.default_material", cfg,
        "%d mesh slots render the engine's default grid material" % len(items),
        "Empty slots, or WorldGridMaterial left in by import: those faces show the grey checker grid in game.",
        count=len(items), items=items,
        fix="Assign the intended material. The automatic fix uses the material named like the slot, or a near-identically "
            "named slot on the same mesh (import typos); anything else is listed for a person.",
        auto_fix="default_materials")]


_USAGE_LABELS = {"used_with_instanced_static_meshes": "Used with Instanced Static Meshes",
                 "used_with_nanite": "Used with Nanite"}


def missing_usage_flags(data, cfg):
    hits = getattr(data, "usage_missing", {}) or {}
    if not hits:
        return []
    items = [{"name": _short(p), "path": p, "detail": "%s missing, %s copies" % (_USAGE_LABELS.get(f, f), format(n, ","))}
             for (p, f), n in sorted(hits.items(), key=lambda kv: -kv[1])]
    return [finding(
        "materials.missing_usage_flags", cfg,
        "%d master usage flags missing (instancing / Nanite)" % len(items),
        "A master needs a usage flag for each kind of geometry it renders on. The editor sets missing ones on the fly, "
        "so the level looks right while you work, but a standalone game or cooked build renders those meshes with the "
        "default grid material.",
        count=len(items), items=items,
        fix="Enable the usage flags on the master (and save it).", auto_fix="material_usage")]


def non_nanite_high_poly(data, cfg):
    limit = cfg.get("max_triangles", 50000)
    items = [{"name": _short(p), "path": p, "detail": "%s tris, %d LOD(s)" % (format(m["triangles_lod0"], ","), m["lods"])}
             for p, m in data.meshes.items()
             if not m["nanite"] and (m["triangles_lod0"] or 0) > limit and m["lods"] <= 1]
    if not items:
        return []
    return [finding(
        "meshes.non_nanite_high_poly", cfg,
        "%d dense meshes without Nanite or LODs" % len(items),
        "Over %s triangles at LOD0 with a single LOD." % format(limit, ","),
        count=len(items), items=items, limit=limit,
        fix="Enable Nanite (opaque/masked) or generate LODs.")]


# --- Materials -----------------------------------------------------------------------------------

def _bases(data):
    return {p: m for p, m in data.materials.items() if m.get("type") == "Material"}


def instruction_count(data, cfg):
    if not data.interactive:
        return [finding("materials.instruction_count", dict(cfg, severity="info"),
                        "Shader instruction counts skipped (headless run)",
                        "Compiled shader statistics are only available in an interactive editor session. "
                        "Run the audit from the editor (or via CoDevKitMCP) to check this rule.")]
    max_ps, max_vs = cfg.get("max_ps", 250), cfg.get("max_vs", 400)
    items = []
    for p, m in _bases(data).items():
        st = m.get("stats")
        if st and (st["ps_instructions"] > max_ps or st["vs_instructions"] > max_vs):
            items.append({"name": _short(p), "path": p,
                          "detail": "PS %d / VS %d instructions" % (st["ps_instructions"], st["vs_instructions"])})
    if not items:
        return []
    return [finding("materials.instruction_count", cfg,
                    "%d materials over the instruction budget" % len(items),
                    "Budget: %d pixel / %d vertex instructions." % (max_ps, max_vs),
                    count=len(items), items=items,
                    fix="Simplify the graph, move work to the vertex shader or to textures, or split into cheaper child masters.")]


def texture_samples(data, cfg):
    limit = cfg.get("max", 8)
    land_limit = cfg.get("landscape_max", 24)   # landscape masters sample a set of maps per paint layer

    def over(m):
        n = m.get("expressions", {}).get("texture_samples", 0)
        return n > (land_limit if m.get("used_on") == "landscape" else limit)
    items = [{"name": _short(p), "path": p, "detail": "%d texture sample nodes%s" % (
                m["expressions"]["texture_samples"], " (landscape, budget %d)" % land_limit if m.get("used_on") == "landscape" else "")}
             for p, m in _bases(data).items() if over(m)]
    if not items:
        return []
    return [finding("materials.texture_samples", cfg,
                    "%d materials with more than %d texture samples" % (len(items), limit),
                    "Counted from the material graph (compile-free).",
                    count=len(items), items=items, limit=limit,
                    fix="Pack channels (ORM/mask maps), share samplers, remove unused branches.")]


def base_property_overrides(data, cfg):
    items = []
    for p, m in data.materials.items():
        ov = m.get("base_overrides") or []
        if ov:
            items.append({"name": _short(p), "path": p,
                          "detail": ", ".join(o.replace("override_", "") for o in ov),
                          "base": _short(m.get("base"))})
    if not items:
        return []
    return [finding("materials.base_property_overrides", cfg,
                    "%d material instances override base properties" % len(items),
                    "Each distinct override set compiles another shader permutation of its master.",
                    count=len(items), items=items,
                    fix="Create a sanctioned child master with those settings and reparent the instances.",
                    auto_fix="material_overrides")]


# --- Textures ------------------------------------------------------------------------------------

def _tex2d(data):
    return {p: t for p, t in data.textures.items() if t.get("type") == "Texture2D"}


def texture_max_size(data, cfg):
    limit = cfg.get("max", 2048)
    allow = cfg.get("allow_patterns", [])
    items = []
    for p, t in _tex2d(data).items():
        size = max(t["effective_width"], t["effective_height"])
        if size > limit and not any(fnmatch.fnmatch(p, pat) for pat in allow):
            items.append({"name": _short(p), "path": p,
                          "detail": "%dx%d (%.1f MB est.)" % (t["effective_width"], t["effective_height"], t["memory_mb_estimate"]),
                          "mb": t["memory_mb_estimate"]})
    if not items:
        return []
    items.sort(key=lambda i: -i["mb"])
    saving = sum(i["mb"] * (1 - 0.25) for i in items)  # one mip down = 1/4 of the memory
    return [finding("textures.max_size", cfg,
                    "%d textures above %d px" % (len(items), limit),
                    "Capping them at %d would save about %.0f MB." % (limit, saving),
                    count=len(items), limit=limit, value=round(saving, 1), items=items,
                    fix="Set Maximum Texture Size (or LOD bias) for non-hero textures; keep 4K only where it's seen up close.",
                    auto_fix="texture_max_size")]


def texture_non_streaming(data, cfg):
    min_size = cfg.get("min_size", 256)
    items = []
    for p, t in _tex2d(data).items():
        size = max(t["width"], t["height"])
        if size < min_size:
            continue
        reasons = []
        if t["never_stream"]:
            reasons.append("Never Stream")
        if not t["power_of_two"]:
            reasons.append("non-power-of-two")
        if t["mip_gen"] == "TMGS_NO_MIPMAPS":
            reasons.append("no mips")
        if reasons and not t.get("virtual_texture"):
            items.append({"name": _short(p), "path": p, "detail": "%dx%d: %s" % (t["width"], t["height"], ", ".join(reasons)),
                          "mb": t["memory_mb_estimate"]})
    if not items:
        return []
    items.sort(key=lambda i: -i["mb"])
    return [finding("textures.non_streaming", cfg,
                    "%d textures can't stream" % len(items),
                    "%.0f MB stays resident regardless of distance." % sum(i["mb"] for i in items),
                    count=len(items), value=round(sum(i["mb"] for i in items), 1), items=items,
                    fix="Clear Never Stream, generate mips, resize to power-of-two.",
                    auto_fix="texture_max_size")]  # the texture fix also clears Never Stream


def texture_non_power_of_two(data, cfg):
    items = [{"name": _short(p), "path": p, "detail": "%dx%d" % (t["width"], t["height"])}
             for p, t in _tex2d(data).items() if not t["power_of_two"]]
    if not items:
        return []
    return [finding("textures.non_power_of_two", cfg,
                    "%d non-power-of-two textures" % len(items),
                    "They can't build full mip chains or stream efficiently.",
                    count=len(items), items=items,
                    fix="Resize in the source and reimport, or pad to power-of-two.")]


def texture_memory_total(data, cfg):
    limit = cfg.get("max_mb", 512)
    total = sum(t.get("memory_mb_estimate", 0) for t in _tex2d(data).values())
    if total <= limit:
        return []
    by_group = {}
    for t in _tex2d(data).values():
        by_group[t["lod_group"]] = by_group.get(t["lod_group"], 0) + t["memory_mb_estimate"]
    items = [{"name": g, "detail": "%.0f MB" % mb} for g, mb in sorted(by_group.items(), key=lambda kv: -kv[1])]
    return [finding("textures.memory_total", cfg,
                    "%.0f MB of textures (budget %d MB)" % (total, limit),
                    "Estimated full-resolution memory of the %d textures this level uses." % len(_tex2d(data)),
                    value=round(total, 1), limit=limit, items=items,
                    fix="Cap non-hero textures at 2K, fix non-streaming textures, pack channels.")]


RULES = {
    "level.repeated_mesh_actors": repeated_mesh_actors,
    "level.empty_actors": empty_actors,
    "level.grouping_actors": grouping_actors,
    "level.primitive_count": primitive_count,
    "level.actor_count": actor_count,
    "meshes.nanite_programmable_raster": nanite_programmable_raster,
    "meshes.nanite_unsupported_material": nanite_unsupported_material,
    "meshes.non_nanite_high_poly": non_nanite_high_poly,
    "meshes.default_material": default_material,
    "materials.missing_usage_flags": missing_usage_flags,
    "materials.instruction_count": instruction_count,
    "materials.texture_samples": texture_samples,
    "materials.base_property_overrides": base_property_overrides,
    "textures.max_size": texture_max_size,
    "textures.non_streaming": texture_non_streaming,
    "textures.non_power_of_two": texture_non_power_of_two,
    "textures.memory_total": texture_memory_total,
}
