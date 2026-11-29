"""Gather the facts an audit needs in one pass over the level and the assets it uses.

Rules (``codevkit.audit.rules``) never touch the engine directly; they read the plain-Python
``AuditData`` built here. That keeps rules fast, testable, and easy for a TA to add.
"""

import collections
import json
import time

import unreal

# Component classes that don't make an actor "do" anything on their own.
_PASSIVE_COMPONENTS = {"SceneComponent", "BillboardComponent", "ArrowComponent"}
# Actor classes that legitimately carry only passive components.
# Actors that legitimately have no rendering components of their own (world structure, editor helpers, and
# World Partition landscapes whose components live in streaming proxies). Shared with fix.remove_empty_actors.
def is_leftover_candidate(cls):
    """Only plain ``Actor`` instances (what imported hierarchies and old pivots are) can be empty / grouping leftovers.
    Any subclass — C++ or Blueprint, e.g. CoDevKit's Weather Controller or a level's manager actors — is assumed to
    do something even with only a scene component, so it's never reported as empty or removed by the cleanup fix."""
    return cls == "Actor" and cls not in _EMPTY_EXEMPT_CLASSES


_EMPTY_EXEMPT_CLASSES = {"WorldSettings", "LevelBounds", "WorldDataLayers", "WorldPartitionMiniMap",
                         "LevelInstance", "PackedLevelActor", "GroupActor", "Note",
                         "Landscape", "LandscapeStreamingProxy", "RecastNavMesh", "NavigationData", "AbstractNavData"}

_MATERIAL_OVERRIDE_FIELDS = ("override_blend_mode", "override_two_sided", "override_shading_model",
                             "override_opacity_mask_clip_value", "override_dithered_lod_transition",
                             "override_cast_dynamic_shadow_as_masked", "override_output_translucent_velocity")

# Bytes per pixel at the top mip, by texture compression setting (BC1=0.5, BC3/BC5/BC7/G8=1, ...).
_BYTES_PER_PIXEL = {
    "TC_DEFAULT": None,  # BC1 or BC3 depending on alpha
    "TC_MASKS": None,
    "TC_NORMALMAP": 1.0,
    "TC_GRAYSCALE": 1.0,
    "TC_DISPLACEMENTMAP": 1.0,
    "TC_ALPHA": 1.0,
    "TC_DISTANCE_FIELD_FONT": 1.0,
    "TC_HDR_COMPRESSED": 1.0,
    "TC_BC7": 1.0,
    "TC_LQ": 0.5,
    "TC_HALF_FLOAT": 2.0,
    "TC_SINGLE_FLOAT": 4.0,
    "TC_VECTOR_DISPLACEMENTMAP": 4.0,
    "TC_EDITOR_ICON": 4.0,
    "TC_USER_INTERFACE2D": 4.0,
    "TC_HDR": 8.0,
    "TC_HDR_F32": 16.0,
}


ENGINE_DEFAULT_MATERIALS = {"WorldGridMaterial", "DefaultMaterial"}


def is_default_material(mat):
    """True for an empty slot or an engine default material (renders the grey checker grid)."""
    if mat is None:
        return True
    p = mat.get_path_name()
    return p.startswith("/Engine/EngineMaterials/") and mat.get_name() in ENGINE_DEFAULT_MATERIALS


def _enum_name(value):
    s = str(value)
    # "<TextureCompressionSettings.TC_DEFAULT: 0>" -> "TC_DEFAULT"
    if "." in s and ":" in s:
        return s.split(".", 1)[1].split(":", 1)[0]
    return s


def _path(obj):
    return obj.get_path_name() if obj else None


def _package(path):
    return path.split(".", 1)[0] if path else path


class AuditData(object):
    """Plain-data snapshot of a level and the assets it uses."""

    def __init__(self):
        self.map_path = None
        self.interactive = False
        self.timings = {}
        self.notes = []

        # Level
        self.actor_count = 0
        self.actor_classes = collections.Counter()
        self.primitive_components = 0
        self.ism_components = 0
        self.ism_instances = 0
        self.ignored_actors = 0
        self.mesh_actor_counts = collections.Counter()      # mesh path -> StaticMeshActor count
        self.mesh_actor_examples = collections.defaultdict(list)
        self.empty_actors = []                               # labels
        self.empty_actor_count = 0
        self.grouping_actors = []                            # passive actors that only parent others
        self.grouping_actor_count = 0

        # Scene: lighting, decals, foliage, landscape, setup actors (collect_scene)
        self.project = {}      # renderer settings that change what a rule means (static lighting allowed, Lumen…)
        self.lights = []       # one dict per light component
        self.decals = []       # one dict per decal component
        self.fx = []           # particle components: {"system": "cascade"|"niagara", "template", ...}
        self.foliage = []      # one dict per foliage type per foliage actor
        self.landscapes = []
        self.legacy = collections.Counter()   # class -> count of deprecated / baked-lighting-only actors
        self.post_process = []

        # Assets used by the level
        self.meshes = {}       # path -> dict
        self.materials = {}    # path -> dict (instances and base materials)
        self.textures = {}     # path -> dict

    def to_json(self):
        return {
            "map": self.map_path,
            "interactive": self.interactive,
            "timings_s": self.timings,
            "notes": self.notes,
            "level": {
                "actors": self.actor_count,
                "actor_classes": dict(self.actor_classes.most_common()),
                "primitive_components": self.primitive_components,
                "ism_components": self.ism_components,
                "ism_instances": self.ism_instances,
                "ignored_actors": self.ignored_actors,
                "static_mesh_actors": sum(self.mesh_actor_counts.values()),
                "unique_meshes_on_actors": len(self.mesh_actor_counts),
                "empty_actors": self.empty_actor_count,
                "grouping_actors": self.grouping_actor_count,
            },
            "project": self.project,
            "scene": {
                "lights": len(self.lights),
                "shadowed_local_lights": sum(1 for l in self.lights if l["local"] and l["shadows"] and l["visible"]),
                "decals": len(self.decals),
                "fx": {"cascade": sum(1 for f in self.fx if f["system"] == "cascade"),
                       "niagara": sum(1 for f in self.fx if f["system"] == "niagara")},
                "foliage_types": len(self.foliage),
                "foliage_instances": sum(f["instances"] for f in self.foliage),
                "landscapes": self.landscapes,
                "legacy_actors": dict(self.legacy),
                "post_process_volumes": self.post_process,
            },
            "meshes": self.meshes,
            "materials": self.materials,
            "textures": self.textures,
        }


def _timed(data, key):
    class _T(object):
        def __enter__(self):
            self.t = time.time()

        def __exit__(self, *a):
            data.timings[key] = round(time.time() - self.t, 2)
    return _T()


def collect(budget, map_path=None, max_examples=5):
    """Load ``map_path`` (or use the open level) and gather everything the rules need."""
    data = AuditData()
    data.interactive = bool(unreal.CoDevKitEditorLibrary.is_interactive_editor())

    if map_path:
        with _timed(data, "load_map"):
            if not unreal.EditorLoadingAndSavingUtils.load_map(map_path):
                raise RuntimeError("Could not load map " + map_path)
    world = unreal.get_editor_subsystem(unreal.UnrealEditorSubsystem).get_editor_world()
    data.map_path = _package(_path(world))

    ignore_tag = budget.get("scope", {}).get("ignore_actor_tag", "CoDevKit:Ignore")
    mesh_components = []

    with _timed(data, "scan_actors"):
        actors = unreal.get_editor_subsystem(unreal.EditorActorSubsystem).get_all_level_actors()
        data.actor_count = len(actors)
        for actor in actors:
            cls = actor.get_class().get_name()
            data.actor_classes[cls] += 1
            if ignore_tag and any(str(t) == ignore_tag for t in actor.tags):
                data.ignored_actors += 1
                continue

            components = actor.get_components_by_class(unreal.ActorComponent)
            comp_classes = set()
            for comp in components:
                comp_cls = comp.get_class().get_name()
                comp_classes.add(comp_cls)
                if (isinstance(comp, unreal.PrimitiveComponent) and comp_cls not in _PASSIVE_COMPONENTS
                        and not _safe_prop(comp, "is_editor_only")):
                    data.primitive_components += 1
                if isinstance(comp, unreal.InstancedStaticMeshComponent):
                    data.ism_components += 1
                    data.ism_instances += comp.get_instance_count()
                    mesh_components.append(comp)
                elif isinstance(comp, unreal.StaticMeshComponent):
                    mesh_components.append(comp)
                elif isinstance(comp, unreal.LightComponent):
                    data.lights.append(_light(actor, comp, comp_cls))
                elif isinstance(comp, unreal.DecalComponent):
                    data.decals.append(_decal(actor, comp))
                elif comp_cls == "ParticleSystemComponent" or comp_cls.startswith("Niagara"):
                    tpl = _gp(comp, "template") if comp_cls == "ParticleSystemComponent" else _gp(comp, "asset")
                    data.fx.append({"actor": actor.get_actor_label(), "system": "cascade" if comp_cls == "ParticleSystemComponent" else "niagara",
                                    "template": _path(tpl), "location": _loc(comp)})
            _scene_actor(data, actor, cls)

            if isinstance(actor, unreal.StaticMeshActor):
                mesh = actor.static_mesh_component.static_mesh
                mesh_path = _path(mesh)
                if mesh_path:
                    data.mesh_actor_counts[mesh_path] += 1
                    examples = data.mesh_actor_examples[mesh_path]
                    if len(examples) < max_examples:
                        examples.append(actor.get_actor_label())
            elif comp_classes <= _PASSIVE_COMPONENTS and is_leftover_candidate(cls):
                if actor.get_attached_actors():
                    # Pure grouping/pivot parent: not removable while children are attached.
                    data.grouping_actor_count += 1
                    if len(data.grouping_actors) < max_examples * 4:
                        data.grouping_actors.append(actor.get_actor_label())
                else:
                    data.empty_actor_count += 1
                    if len(data.empty_actors) < max_examples * 4:
                        data.empty_actors.append(actor.get_actor_label())

    with _timed(data, "meshes"):
        data.component_copies = collections.Counter()   # mesh path -> placed copies (actors + instances)
        data.usage_missing = collections.Counter()      # (base material, usage flag) -> copies rendering without it
        slot_overrides = collections.Counter()           # (mesh path, slot) -> copies overriding that slot
        component_materials = collections.Counter()
        material_objs = {}   # keep the objects: dynamic instances (MIDs from Blueprints) are transient, can't be reloaded by path
        mesh_objs = {}
        for comp in mesh_components:
            mesh = comp.static_mesh
            if not mesh:
                continue
            mesh_objs[_path(mesh)] = mesh
            n_copies = comp.get_instance_count() if isinstance(comp, unreal.InstancedStaticMeshComponent) else 1
            flags = (["used_with_instanced_static_meshes"] if isinstance(comp, unreal.InstancedStaticMeshComponent) else []) + \
                (["used_with_nanite"] if mesh.get_editor_property("nanite_settings").get_editor_property("enabled") else [])
            if flags:
                for mat in comp.get_materials():
                    base = mat.get_base_material() if mat else None
                    if base and not base.get_path_name().startswith("/Engine/"):
                        for f in flags:
                            if not _safe_prop(base, f):
                                data.usage_missing[(_path(base), f)] += n_copies
            data.component_copies[_path(mesh)] += n_copies
            for i, ov in enumerate(comp.get_editor_property("override_materials") or []):
                if ov is not None and not is_default_material(ov):   # this copy hides the mesh's slot material
                    slot_overrides[(_path(mesh), i)] += n_copies
            for mat in comp.get_editor_property("override_materials") or []:
                if mat:
                    if isinstance(mat, unreal.MaterialInstanceDynamic):
                        mat = mat.get_editor_property("parent") or mat  # the asset it was made from
                    component_materials[_path(mat)] += 1
                    material_objs[_path(mat)] = mat
        for path, mesh in mesh_objs.items():
            nanite = mesh.get_editor_property("nanite_settings").get_editor_property("enabled")
            try:
                tris = mesh.get_num_triangles(0)
            except Exception:
                tris = None
            slots = [_path(s.material_interface) for s in mesh.static_materials]
            # Slots that render the engine's checker grid: no material, or an engine default material left in by import.
            default_slots = [{"index": i, "slot": str(s.material_slot_name), "material": _path(s.material_interface),
                              "showing": data.component_copies[path] - slot_overrides[(path, i)]}
                             for i, s in enumerate(mesh.static_materials) if is_default_material(s.material_interface)]
            default_slots = [s for s in default_slots if s["showing"] > 0]   # only slots some copy actually renders
            data.meshes[path] = {
                "default_slots": default_slots,
                "nanite": bool(nanite),
                "triangles_lod0": tris,
                "lods": mesh.get_num_lods(),
                "materials": slots,
                "actor_copies": data.mesh_actor_counts.get(path, 0),
                "placed": data.component_copies.get(path, 0),
            }

    with _timed(data, "scene"):
        data.project.update(_project_settings())
        try:
            data.foliage = json.loads(unreal.CoDevKitEditorLibrary.describe_foliage(world))
        except Exception as e:  # older plugin binary without DescribeFoliage
            data.notes.append("foliage: %s" % e)
        # Decal and landscape materials render too: their textures count towards memory, their graphs towards cost.
        for d in data.decals:
            if d["material"]:
                material_objs.setdefault(d["material"], d.pop("_mat"))
                component_materials[d["material"]] += 1
            d.pop("_mat", None)
        for l in data.landscapes:
            if l.get("_mat"):
                material_objs.setdefault(l["material"], l["_mat"])
                component_materials[l["material"]] += 0
            l.pop("_mat", None)

    with _timed(data, "materials"):
        used = set(component_materials)
        for m in data.meshes.values():
            used.update(p for p in m["materials"] if p)
        for path in sorted(used):
            mat = material_objs.get(path) or unreal.load_asset(path)
            if not mat:
                data.notes.append("material not loadable: %s" % path)
                continue
            _collect_material(data, mat, component_materials.get(path, 0))
            data.materials[path]["referenced"] = True
        # What each material is used on (landscape and decal graphs have their own sampling budgets).
        for kind, paths in (("decal", {d["material"] for d in data.decals}), ("landscape", {l["material"] for l in data.landscapes})):
            for path in paths:
                m = data.materials.get(path)
                if m:
                    m["used_on"] = kind
                    base = data.materials.get(m.get("base"))
                    if base is not None:
                        base["used_on"] = kind

    with _timed(data, "textures"):
        # Only materials the level actually renders with; bases gathered as parents don't count
        # (their parameter defaults are usually overridden by every instance).
        texture_paths = set()
        for m in data.materials.values():
            if m.get("referenced"):
                texture_paths.update(m.get("textures", []))
        registry = unreal.AssetRegistryHelpers.get_asset_registry()
        for path in sorted(texture_paths):
            _collect_texture(data, path, registry)

    return data


# --- Scene: lights, decals, landscape, setup -------------------------------------------------------

# Actors that only matter for baked lighting or were replaced in UE5. With static lighting disabled
# (r.AllowStaticLighting=False, the Lumen default) Lightmass volumes/portals do nothing at all.
_BAKED_ONLY = {"LightmassImportanceVolume", "LightmassPortal", "LightmassCharacterIndirectDetailVolume", "PrecomputedVisibilityVolume"}
_DEPRECATED = {"AtmosphericFog": "SkyAtmosphere"}
_REFLECTION_CAPTURES = {"SphereReflectionCapture", "BoxReflectionCapture", "PlaneReflectionCapture"}


def _gp(obj, name, default=None):
    try:
        return obj.get_editor_property(name)
    except Exception:
        return default


def _loc(comp):
    v = comp.get_world_location()
    return (round(v.x), round(v.y), round(v.z))


def _light(actor, comp, comp_cls):
    local = isinstance(comp, unreal.LocalLightComponent)
    return {
        "actor": actor.get_actor_label(), "owner_class": actor.get_class().get_name(), "component": comp.get_name(),
        "type": comp_cls.replace("Component", ""), "local": local,
        "mobility": _enum_name(_gp(comp, "mobility")).upper(),
        "shadows": bool(_gp(comp, "cast_shadows")),
        "visible": bool(_gp(comp, "visible", True)) and bool(_gp(comp, "affects_world", True)) and (_gp(comp, "intensity", 1) or 0) > 0,
        "radius": float(_gp(comp, "attenuation_radius") or 0) if local else None,
        "max_draw_distance": float(_gp(comp, "max_draw_distance") or 0),
        "volumetric": float(_gp(comp, "volumetric_scattering_intensity") or 0),
        "light_function": _path(_gp(comp, "light_function_material")),
        "ies": _path(_gp(comp, "ies_texture")),
        "location": _loc(comp),
    }


def _decal(actor, comp):
    mat = _gp(comp, "decal_material")
    if isinstance(mat, unreal.MaterialInstanceDynamic):
        mat = mat.get_editor_property("parent") or mat
    size, scale = _gp(comp, "decal_size"), comp.get_world_scale()
    extent = [abs(size.x * scale.x), abs(size.y * scale.y), abs(size.z * scale.z)] if size else [0, 0, 0]
    return {"actor": actor.get_actor_label(), "owner_class": actor.get_class().get_name(), "component": comp.get_name(),
            "material": _path(mat), "_mat": mat, "extent": [round(e) for e in extent],   # half-size of the projection box, cm
            "fade_screen_size": float(_gp(comp, "fade_screen_size") or 0), "sort_order": int(_gp(comp, "sort_order") or 0),
            "visible": bool(_gp(comp, "visible", True)), "location": _loc(comp)}


def _scene_actor(data, actor, cls):
    if cls in _BAKED_ONLY or cls in _DEPRECATED or cls in _REFLECTION_CAPTURES:
        data.legacy[cls] += 1
    elif cls == "Brush":   # BSP geometry (volumes are subclasses with their own class names)
        data.legacy["Brush"] += 1
    elif isinstance(actor, unreal.LandscapeProxy):
        mat = _gp(actor, "landscape_material")
        data.landscapes.append({"actor": actor.get_actor_label(), "class": cls, "material": _path(mat), "_mat": mat,
                                "nanite": bool(_gp(actor, "enable_nanite"))})
    elif cls == "PostProcessVolume":
        data.post_process.append({"actor": actor.get_actor_label(), "unbound": bool(_gp(actor, "unbound"))})
    elif cls == "ExponentialHeightFog":
        fog = actor.get_component_by_class(unreal.ExponentialHeightFogComponent)
        data.project["volumetric_fog"] = bool(_gp(fog, "volumetric_fog") or _gp(fog, "enable_volumetric_fog"))


def _cvar_int(name, default=None):
    try:
        return unreal.SystemLibrary.get_console_variable_int_value(name)
    except Exception:
        return default


def _project_settings():
    out = {
        "allow_static_lighting": bool(_cvar_int("r.AllowStaticLighting", 1)),
        "lumen_gi": _cvar_int("r.DynamicGlobalIlluminationMethod") == 1,
        "lumen_reflections": _cvar_int("r.ReflectionMethod") == 1,
        "virtual_shadow_maps": bool(_cvar_int("r.Shadow.Virtual.Enable", 0)),
    }
    return out


def _collect_material(data, mat, component_override_count=0):
    path = _path(mat)
    if not mat or path in data.materials:
        return
    mel = unreal.MaterialEditingLibrary
    entry = {"type": mat.get_class().get_name(), "component_overrides": component_override_count}

    if isinstance(mat, unreal.MaterialInstance):
        parent = mat.get_editor_property("parent")
        entry["parent"] = _path(parent)
        base = mat.get_base_material()
        entry["base"] = _path(base)
        overrides = mat.get_editor_property("base_property_overrides")
        entry["base_overrides"] = [f for f in _MATERIAL_OVERRIDE_FIELDS if _safe_prop(overrides, f)]
        # Effective values where the instance overrides its base (blend mode matters for Nanite).
        if "override_blend_mode" in entry["base_overrides"]:
            entry["blend_mode"] = _enum_name(overrides.get_editor_property("blend_mode"))
        if "override_two_sided" in entry["base_overrides"]:
            entry["two_sided"] = bool(overrides.get_editor_property("two_sided"))
        textures = set()
        try:
            for name in mel.get_texture_parameter_names(base):
                tex = mel.get_material_instance_texture_parameter_value(mat, name)
                if tex:
                    textures.add(_path(tex))
        except Exception as e:  # pragma: no cover - defensive
            data.notes.append("texture params of %s: %s" % (path, e))
        entry["textures"] = sorted(textures)
        data.materials[path] = entry
        if base:
            _collect_material(data, base)
            # Plus textures the base samples directly (not exposed as parameters).
            entry["textures"] = sorted(set(entry["textures"]) | set(data.materials.get(_path(base), {}).get("textures_fixed", [])))
        return

    if isinstance(mat, unreal.Material):
        desc = json.loads(unreal.CoDevKitEditorLibrary.describe_material(mat))
        entry.update(desc)
        entry["base"] = path
        used = set(_path(t) for t in mel.get_used_textures(mat) if t)
        param_defaults = set()
        for name in mel.get_texture_parameter_names(mat):
            tex = mel.get_material_default_texture_parameter_value(mat, name)
            if tex:
                param_defaults.add(_path(tex))
        entry["textures"] = sorted(used)                       # what this material renders with itself
        entry["textures_fixed"] = sorted(used - param_defaults)  # non-parameter textures, inherited by instances
        entry["texture_parameters"] = len(param_defaults)
        if data.interactive:
            try:
                st = mel.get_statistics(mat)
                entry["stats"] = {
                    "ps_instructions": st.num_pixel_shader_instructions,
                    "vs_instructions": st.num_vertex_shader_instructions,
                    "ps_texture_samples": st.num_pixel_texture_samples,
                    "vs_texture_samples": st.num_vertex_texture_samples,
                    "samplers": st.num_samplers,
                }
            except Exception as e:  # pragma: no cover - defensive
                data.notes.append("statistics of %s: %s" % (path, e))
        data.materials[path] = entry
        return

    entry["note"] = "unsupported material type"
    data.materials[path] = entry


def _safe_prop(obj, name):
    try:
        return bool(obj.get_editor_property(name))
    except Exception:
        return False


def _collect_texture(data, path, registry):
    tex = unreal.load_asset(path)
    if not isinstance(tex, unreal.Texture2D):
        data.textures[path] = {"type": tex.get_class().get_name() if tex else None}
        return
    asset = unreal.EditorAssetLibrary.find_asset_data(path)
    if asset and not asset.is_valid():
        asset = None
    dims = str(asset.get_tag_value("Dimensions") or "") if asset else ""
    try:
        w, h = [int(v) for v in dims.split("x")[:2]]
    except ValueError:
        w, h = tex.blueprint_get_size_x(), tex.blueprint_get_size_y()
    has_alpha = str(asset.get_tag_value("HasAlphaChannel")).lower() == "true" if asset else False

    compression = _enum_name(tex.get_editor_property("compression_settings"))
    max_size = tex.get_editor_property("max_texture_size") or 0
    lod_bias = tex.get_editor_property("lod_bias") or 0
    mipgen = _enum_name(tex.get_editor_property("mip_gen_settings"))
    never_stream = bool(tex.get_editor_property("never_stream"))

    eff_w, eff_h = w, h
    if max_size > 0:
        scale = min(1.0, float(max_size) / max(w, h, 1))
        eff_w, eff_h = int(w * scale), int(h * scale)
    if lod_bias > 0:
        eff_w, eff_h = max(1, eff_w >> lod_bias), max(1, eff_h >> lod_bias)

    bpp = _BYTES_PER_PIXEL.get(compression, 1.0)
    if bpp is None:
        bpp = 1.0 if has_alpha else 0.5
    mip_factor = 1.0 if mipgen == "TMGS_NO_MIPMAPS" else 4.0 / 3.0
    memory_mb = eff_w * eff_h * bpp * mip_factor / (1024.0 * 1024.0)

    data.textures[path] = {
        "type": "Texture2D",
        "width": w, "height": h,
        "effective_width": eff_w, "effective_height": eff_h,
        "power_of_two": _is_pow2(w) and _is_pow2(h),
        "compression": compression,
        "has_alpha": has_alpha,
        "lod_group": _enum_name(tex.get_editor_property("lod_group")),
        "max_texture_size": max_size,
        "lod_bias": lod_bias,
        "mip_gen": mipgen,
        "never_stream": never_stream,
        "virtual_texture": bool(tex.get_editor_property("virtual_texture_streaming")),
        "memory_mb_estimate": round(memory_mb, 2),
    }


def _is_pow2(n):
    return n > 0 and (n & (n - 1)) == 0
