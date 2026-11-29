"""CoDevKit Retrofit — add a shared material feature to a project's existing master materials.

The feature is a **material function** whose inputs and outputs are named after material properties
(``BaseColor``, ``Metallic``, ``Roughness``, ``Normal`` …). Injecting it into a master:

* routes each property's current source into the function input of the same name,
* routes the function output of the same name back into the property,
* leaves everything else in the graph untouched (one new node: the tagged function call).

So any function that follows the naming convention can be retrofitted; weather is the first one shipped:
``/CoDevKit/Retrofit/Weather/MF_CDK_Weather`` driven by ``MPC_CDK_Weather`` (Wetness, Puddles, Snow) and the
``CoDevKit Weather Controller`` actor / ``codev.weather`` console command.

Safety
------
* **Dry run by default** — reports each master: eligible or why not, which properties would be rerouted.
* **Backup** — before a master is saved its ``.uasset`` is copied to ``Saved/CoDevKit/Retrofit/Backup/<run>/``.
  A swap manifest next to it lets ``RunBenchmark.ps1 -AltSwap`` benchmark original vs retrofitted interleaved.
* **Revert** — ``remove()`` reconnects the original sources and deletes the tagged call; no backup needed.
* **Idempotent** — a master that already has the call is skipped.

Editor::

    import codevkit
    codevkit.retrofit.build_weather_assets()                  # (re)build the shipped function + collection
    codevkit.retrofit.run("weather", map_path="/Game/Maps/City")                 # dry run: masters used by the map
    codevkit.retrofit.run("weather", materials=["/Game/M_Master"], dry_run=False) # apply
    codevkit.retrofit.run("weather", materials=["/Game/M_Master"], revert=True, dry_run=False)
"""

import datetime
import json
import os
import shutil
import time

import unreal

from . import budget as budget_mod

L = unreal.MaterialEditingLibrary
TAG_PREFIX = "CDK_Retrofit:"

WEATHER_FOLDER = "/CoDevKit/Retrofit/Weather"
WEATHER_FUNCTION = WEATHER_FOLDER + "/MF_CDK_Weather"
WEATHER_COLLECTION = WEATHER_FOLDER + "/MPC_CDK_Weather"
NOISE_TEXTURE = "/Engine/EngineMaterials/Good64x64TilingNoiseHighFreq"
RAIN_MASK_TARGET = WEATHER_FOLDER + "/RT_CDK_RainMask"

# function pin name -> material property
PROPERTIES = {
    "BaseColor": unreal.MaterialProperty.MP_BASE_COLOR,
    "Metallic": unreal.MaterialProperty.MP_METALLIC,
    "Specular": unreal.MaterialProperty.MP_SPECULAR,
    "Roughness": unreal.MaterialProperty.MP_ROUGHNESS,
    "Normal": unreal.MaterialProperty.MP_NORMAL,
    "EmissiveColor": unreal.MaterialProperty.MP_EMISSIVE_COLOR,
    "AmbientOcclusion": unreal.MaterialProperty.MP_AMBIENT_OCCLUSION,
    "SubsurfaceColor": unreal.MaterialProperty.MP_SUBSURFACE_COLOR,   # foliage masters only (light through leaves)
}
FOLIAGE_ONLY_PINS = {"SubsurfaceColor"}

AGE_FUNCTION = WEATHER_FOLDER + "/MF_CDK_Age"

FEATURES = {
    # layer: stacking order between features, whichever is applied first (higher = nearer the material output).
    "weather": {"function": WEATHER_FUNCTION, "layer": 20, "description": "Wetness, puddles, snow, rain ripples; rain mask"},
    "age": {"function": AGE_FUNCTION, "layer": 10, "description": "Sun fade, grime, streaks, moss, rust, dust, ash; one Age slider"},
}


def _layer_of(call):
    feature = str(call.get_editor_property("desc"))[len(TAG_PREFIX):]
    return FEATURES.get(feature, {}).get("layer", 0)


# ----------------------------------------------------------------------------------------------- asset building

def _asset_tools():
    return unreal.AssetToolsHelpers.get_asset_tools()


def _exists(path):
    # The asset registry may not have scanned plugin content yet in a commandlet: try loading too.
    return unreal.EditorAssetLibrary.does_asset_exist(path) or unreal.load_asset(path) is not None


def _create_or_load(path, cls, factory, rebuild):
    if _exists(path):
        return unreal.load_asset(path), rebuild
    folder, name = path.rsplit("/", 1)
    return _asset_tools().create_asset(name, folder, cls, factory), True


def build_weather_collection(rebuild=False):
    mpc, fresh = _create_or_load(WEATHER_COLLECTION, unreal.MaterialParameterCollection,
                                 unreal.MaterialParameterCollectionFactoryNew(), rebuild)
    changed = False
    for name, default in (("Wetness", 0.0), ("Puddles", 0.0), ("Snow", 0.0), ("WetRoughness", 0.08), ("Rain", 0.0)):
        # C++ helper: keeps existing IDs (materials reference parameters by GUID), gives new ones a fresh GUID.
        changed |= unreal.CoDevKitEditorLibrary.ensure_collection_scalar_parameter(mpc, name, default)
    # (centre X, centre Y, size, capture height) of the rain mask; size 0 = no mask (everything open sky).
    # Age feature: AgeA = (Age, SunFade, Grime, Streaks), AgeB = (Dust, Ash, Moss, Rust), SunDirection = towards the
    # sun, Wind = (wind X, wind Y, ground Z). All written by the Weather Controller.
    for name, default in (("RainMaskArea", (0, 0, 0, 0)), ("AgeA", (0, 0, 0, 0)), ("AgeB", (0, 0, 0, 0)),
                          ("SunDirection", (0.5, 0.3, 0.8, 0)), ("Wind", (1, 0, 0, 0))):
        changed |= unreal.CoDevKitEditorLibrary.ensure_collection_vector_parameter(mpc, name, unreal.LinearColor(*default))
    if changed or fresh:
        unreal.EditorAssetLibrary.save_loaded_asset(mpc, False)
    return mpc


def build_rain_mask_target():
    """RGBA16F 1024² render target the Weather Controller captures into (scene colour, depth in alpha — the capture
    mode that includes Nanite). 8 MB; ~30 cm per pixel over the default 300 m area. Settings are enforced on reuse."""
    if _exists(RAIN_MASK_TARGET):
        rt = unreal.load_asset(RAIN_MASK_TARGET)
    else:
        folder, name = RAIN_MASK_TARGET.rsplit("/", 1)
        rt = _asset_tools().create_asset(name, folder, unreal.TextureRenderTarget2D, unreal.TextureRenderTargetFactoryNew())
    rt.set_editor_property("render_target_format", unreal.TextureRenderTargetFormat.RTF_RGBA16F)
    rt.set_editor_property("size_x", 1024)
    rt.set_editor_property("size_y", 1024)
    rt.set_editor_property("address_x", unreal.TextureAddress.TA_CLAMP)
    rt.set_editor_property("address_y", unreal.TextureAddress.TA_CLAMP)
    rt.set_editor_property("clear_color", unreal.LinearColor(0, 0, 0, 60000))   # alpha = far: "nothing above" until captured
    unreal.EditorAssetLibrary.save_loaded_asset(rt, False)
    return rt


def _custom(g, x, y, desc, output_type, names, sources, code):
    """A Custom HLSL node with named inputs wired from ``sources``."""
    e = g.node(unreal.MaterialExpressionCustom, x, y, description=desc, output_type=output_type, code=code)
    inputs = []
    for n in names:
        ci = unreal.CustomInput()
        ci.set_editor_property("input_name", n)
        inputs.append(ci)
    e.set_editor_property("inputs", inputs)
    for n, src in zip(names, sources):
        g.link(src, e, n)
    return e


ACCUM_HLSL = r"""
// Height-aware accumulation (snow): brightness of the surface stands in for height (dark crevices are low), so cover
// fills low spots first and spreads onto high points and steeper faces as the amount rises.
float h = saturate(dot(BC, float3(0.3, 0.59, 0.11)) * 1.6);
float fill = Amt * 1.5 - (1.0 - Up) * 1.2;
return saturate((fill + (0.5 - h) * 0.6) * 4.0) * saturate(Amt * 4.0) * Opt;
"""

RAIN_MASK_HLSL = r"""
// Area = (centre X, centre Y, size, capture height); size 0 = no mask captured.
if (Area.z <= 0.0) return 1.0;
float2 p = WorldPos.xy + VNormal.xy * 40.0 - Area.xy;
// Top-down capture (pitch -90, yaw 0): image right = +Y, image up = +X.
float2 uv = float2(p.y, -p.x) / Area.z + 0.5;
if (any(uv < 0.0) || any(uv > 1.0)) return 1.0;
float depth = Texture2DSampleLevel(Tex, TexSampler, uv, 0).a; // scene depth (cm) from the capture camera
float top = Area.w - depth;                       // highest surface above this point
return saturate((WorldPos.z - top + 60.0) / 40.0); // at or within 20 cm below the top = open sky; 60 cm below = sheltered
"""

RIPPLE_HLSL = r"""
// Two offset layers of 35 cm cells; each cell spawns an expanding ring on its own random clock.
float2 p = WorldPos.xy / 35.0;
float2 n = 0;
[unroll] for (int layer = 0; layer < 2; layer++)
{
    float2 q = p + layer * float2(0.37, 0.61);
    float2 cell = floor(q);
    float2 f = frac(q) - 0.5;
    float h = frac(sin(dot(cell + layer * 17.0, float2(12.9898, 78.233))) * 43758.5453);
    float2 c = (float2(frac(h * 7.13), frac(h * 3.71)) - 0.5) * 0.5;
    float t = frac(Time * (0.6 + 0.4 * h) + h);
    float2 d = f - c;
    float r = length(d) + 1e-4;
    float x = (r - t * 0.45) * 30.0;
    float ring = sin(clamp(x, -3.14159, 3.14159)) * (1.0 - t) * step(abs(x), 3.14159);
    n += d / r * ring * step(h, Rain);   // light rain = fewer active cells
}
return n * 0.6;
"""


class _Graph:
    """Tiny helper for building a material function graph from Python."""

    def __init__(self, mf):
        self.mf = mf

    def node(self, cls, x, y, **props):
        e = L.create_material_expression_in_function(self.mf, cls, x, y)
        for k, v in props.items():
            e.set_editor_property(k, v)
        return e

    def link(self, src, dst, pin="", out=""):
        if L.connect_material_expressions(src, out, dst, pin):
            return
        if pin == "":  # single-input nodes that name their pin (e.g. Normalize's "VectorInput")
            names = [str(n) for n in L.get_material_expression_input_names(dst)]
            if names and L.connect_material_expressions(src, out, dst, names[0]):
                return
        raise RuntimeError("connect failed: %s.%s -> %s.%s" % (src.get_name(), out, dst.get_name(), pin))

    def op(self, cls, x, y, a=None, b=None, **props):
        e = self.node(cls, x, y, **props)
        if a is not None:
            self.link(a, e, "A")
        if b is not None:
            self.link(b, e, "B")
        return e

    def lerp(self, x, y, a=None, b=None, alpha=None, **props):
        e = self.op(unreal.MaterialExpressionLinearInterpolate, x, y, a, b, **props)
        if alpha is not None:
            self.link(alpha, e, "Alpha")
        return e

    def unary(self, cls, x, y, src, **props):
        e = self.node(cls, x, y, **props)
        self.link(src, e)
        return e

    def mask(self, x, y, src, r=False, g=False, b=False, a=False):
        return self.unary(unreal.MaterialExpressionComponentMask, x, y, src, r=r, g=g, b=b, a=a)

    def mpc(self, x, y, collection, name):
        return self.node(unreal.MaterialExpressionCollectionParameter, x, y, collection=collection, parameter_name=name)


def build_weather_function(rebuild=False):
    """Build ``MF_CDK_Weather`` (deterministic, so the asset can always be regenerated from this code).

    Three quality tiers through Quality Switch nodes (material quality follows scalability: Low → Low,
    Medium → Medium, High/Epic → High); the shader compiler strips what a tier doesn't use:
      Low          wetness + snow                                             (+1 texture sample: none)
      Medium       + rain mask (sheltered = dry, no puddles/snow) + puddles   (+2 samples: noise, rain mask)
      High / Epic  + rain ripples in puddles (Custom HLSL, two layers of cells)
    Rain mask: ``exposure = saturate((z - top + 30) / 60)`` where ``top`` is the highest surface above the pixel from the
    Weather Controller's top-down depth capture (``RT_CDK_RainMask``, area in ``MPC.RainMaskArea``); wet, puddles and
    snow are multiplied by it. Ripples need ``MPC.Rain`` > 0 and only show inside puddles.

    Per tier, the wet/snow maths (one extra texture sample, ~30 ALU):
      up      = saturate(VertexNormalWS.z)
      wet     = Wetness * CDK_WeatherAmount * lerp(0.65, 1, up)            # walls get less rain than floors
      porous  = wet * Roughness * (1 - Metallic)                           # rough dielectrics darken most
      color   = BaseColor * lerp(1, 0.35, porous);  rough = lerp(Roughness, WetRoughness, wet)   # MPC, default 0.08
      puddle  = saturate((noise(worldXY / 20 m) + Puddles - 1) * 6) * saturate((up - 0.92) * 12.5) * wet
      rough   = lerp(rough, 0.03, puddle)
      snow    = saturate((up + Snow - 1) * 3) * CDK_WeatherAmount
      color   = lerp(color, snow colour, snow); rough = lerp(rough, 0.6, snow); metal = lerp(metal, 0, snow)
      normal  = lerp(Normal, (0,0,1), max(puddle, 0.7 * snow))             # water/snow flatten detail
    ``CDK_WeatherAmount`` (scalar parameter, default 1) lets a material instance opt out (interiors: 0).
    """
    mpc = build_weather_collection()
    # Clearing a function in place leaves stale nodes behind, and call nodes link to pins by GUID, so a rebuilt
    # function is a fresh asset — refused while a master still uses it (revert that feature first).
    mf, fresh = _fresh_function(WEATHER_FUNCTION, rebuild, "CoDevKit Retrofit: wetness, puddles, snow, rain ripples, "
                                "rain mask. Inputs/outputs are named after material properties so the retrofit can "
                                "wire it into any master.")
    if not fresh:
        return mf
    g = _Graph(mf)
    FT = unreal.FunctionInputType

    def fin(name, kind, preview, prio, y):
        # Default for unconnected pins = the node wired into "Preview" (FVector4f PreviewValue isn't settable from Python).
        e = g.node(unreal.MaterialExpressionFunctionInput, -1800, y, input_name=name, input_type=kind,
                   use_preview_value_as_default=True, sort_priority=prio)
        if kind == FT.FUNCTION_INPUT_SCALAR:
            d = g.node(unreal.MaterialExpressionConstant, -2000, y, r=preview[0])
        else:
            d = g.node(unreal.MaterialExpressionConstant3Vector, -2000, y,
                       constant=unreal.LinearColor(preview[0], preview[1], preview[2], 1))
        g.link(d, e, "Preview")
        return e

    bc_in = fin("BaseColor", FT.FUNCTION_INPUT_VECTOR3, (0.5, 0.5, 0.5, 0), 0, -600)
    me_in = fin("Metallic", FT.FUNCTION_INPUT_SCALAR, (0, 0, 0, 0), 1, -300)
    ro_in = fin("Roughness", FT.FUNCTION_INPUT_SCALAR, (0.5, 0, 0, 0), 2, 0)
    no_in = fin("Normal", FT.FUNCTION_INPUT_VECTOR3, (0, 0, 1, 0), 3, 300)
    # Foliage: 1 on foliage masters (set by the retrofit) — no puddles/ripples on leaves; the subsurface colour (light
    # through the leaf) whitens under snow and darkens when wet, so a snowy leaf doesn't glow green when backlit.
    fol_in = fin("Foliage", FT.FUNCTION_INPUT_SCALAR, (0, 0, 0, 0), 4, 600)
    sss_in = fin("SubsurfaceColor", FT.FUNCTION_INPUT_VECTOR3, (1, 1, 1, 0), 5, 900)

    M = unreal.MaterialExpressionMultiply

    # ---- Shared coverage terms. Vertex normal × two-sided sign: the back face of a two-sided leaf faces the other way,
    # so its underside doesn't collect snow.
    vn = g.op(M, -2400, 700, g.node(unreal.MaterialExpressionVertexNormalWS, -2600, 700),
              g.node(unreal.MaterialExpressionTwoSidedSign, -2600, 800))
    up = g.unary(unreal.MaterialExpressionSaturate, -2000, 700, g.mask(-2200, 700, vn, b=True))
    amount = g.node(unreal.MaterialExpressionScalarParameter, -2400, 900, parameter_name="CDK_WeatherAmount",
                    default_value=1.0, group="CDK Weather", sort_priority=0)
    wetness = g.mpc(-2400, 1050, mpc, "Wetness")
    puddles = g.mpc(-2400, 1200, mpc, "Puddles")
    snow_p = g.mpc(-2400, 1350, mpc, "Snow")
    wet_rough = g.mpc(-2400, 1500, mpc, "WetRoughness")
    rain = g.mpc(-2400, 1650, mpc, "Rain")
    area = g.mpc(-2400, 1800, mpc, "RainMaskArea")
    wpos = g.node(unreal.MaterialExpressionWorldPosition, -2400, 1950)

    wet_open = g.op(M, -1600, 900, g.op(M, -1800, 950, wetness, amount),
                    g.lerp(-1800, 750, alpha=up, const_a=0.65, const_b=1.0))
    # Snow builds up: fills dark crevices / low spots first, then spreads onto high points and steeper faces.
    snow_open = _custom(g, -1600, 1100, "CDK snow build-up (cover)", unreal.CustomMaterialOutputType.CMOT_FLOAT1,
                        ["Up", "Amt", "BC", "Opt"], [up, snow_p, bc_in, amount], ACCUM_HLSL)

    # ---- Rain mask (Medium+): top-down depth captured by the Weather Controller. Pixels below the highest surface
    # above them are sheltered. Lookups are pushed 40 cm along the surface normal so walls sample the open side.
    mask_rt = g.node(unreal.MaterialExpressionTextureObject, -2400, 2100, texture=build_rain_mask_target(),
                     sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    exposure = _custom(g, -1900, 2000, "CDK rain mask (1 = open sky, 0 = sheltered)", unreal.CustomMaterialOutputType.CMOT_FLOAT1,
                       ["WorldPos", "VNormal", "Area", "Tex"], [wpos, vn, area, mask_rt], RAIN_MASK_HLSL)
    wet_masked = g.op(M, -1400, 1300, wet_open, exposure)
    snow_masked = g.op(M, -1400, 1450, snow_open, exposure)

    # ---- Puddle pattern: low-frequency world-space noise on near-flat, up-facing surfaces
    uv = g.op(M, -2000, 2300, g.mask(-2200, 2300, wpos, r=True, g=True), const_b=0.0005)
    noise = g.node(unreal.MaterialExpressionTextureSample, -1800, 2300, texture=unreal.load_asset(NOISE_TEXTURE),
                   sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_GRAYSCALE)
    g.link(uv, noise, "UVs")
    pud_add = g.op(unreal.MaterialExpressionAdd, -1600, 2300, None, puddles)
    g.link(noise, pud_add, "A", out="R")
    pud_raw = g.unary(unreal.MaterialExpressionSaturate, -1000, 2300,
                      g.op(M, -1200, 2300, g.op(unreal.MaterialExpressionSubtract, -1400, 2300, pud_add, const_b=1.0),
                           const_b=6.0))
    flat = g.unary(unreal.MaterialExpressionSaturate, -1600, 2500,
                   g.op(M, -1800, 2500, g.op(unreal.MaterialExpressionSubtract, -2000, 2500, up, const_b=0.92),
                        const_b=12.5))
    not_fol = g.unary(unreal.MaterialExpressionOneMinus, -1400, 2650, fol_in)
    puddle = g.op(M, -800, 2500, g.op(M, -1000, 2500, g.op(M, -1200, 2500, pud_raw, flat), wet_masked), not_fol)

    # ---- Ripples (High/Epic): animated rings in puddles while it rains
    ripple = _custom(g, -1400, 2700, "CDK rain ripples (XY normal offset)", unreal.CustomMaterialOutputType.CMOT_FLOAT2,
                     ["WorldPos", "Time", "Rain"], [wpos, g.node(unreal.MaterialExpressionTime, -1700, 2750), rain],
                     RIPPLE_HLSL)
    ripple_n = g.op(unreal.MaterialExpressionAppendVector, -1000, 2700, g.op(M, -1200, 2700, ripple, puddle),
                    g.node(unreal.MaterialExpressionConstant, -1200, 2850, r=0.0))

    snow_col = g.node(unreal.MaterialExpressionConstant3Vector, -800, -900, constant=unreal.LinearColor(0.82, 0.85, 0.9, 1))
    up_n = g.node(unreal.MaterialExpressionConstant3Vector, -800, 450, constant=unreal.LinearColor(0, 0, 1, 1))
    one_minus_metal = g.unary(unreal.MaterialExpressionOneMinus, -1400, -250, me_in)

    def surface(x, wet, snow, pud=None, ripples=False):
        """Base color / metallic / roughness / normal for one quality tier."""
        porous = g.op(M, x, -350, g.op(M, x - 150, -400, wet, ro_in), one_minus_metal)
        color = g.op(M, x + 300, -600, bc_in, g.lerp(x + 150, -450, alpha=porous, const_a=1.0, const_b=0.35))
        # Gloss target is global (MPC WetRoughness): below ~0.4 Lumen starts tracing reflections on wet surfaces.
        rough = g.lerp(x + 150, 0, a=ro_in, b=wet_rough, alpha=wet)
        if pud is not None:
            rough = g.lerp(x + 300, 100, a=rough, alpha=pud, const_b=0.03)
        color = g.lerp(x + 450, -600, a=color, b=snow_col, alpha=snow)
        rough = g.lerp(x + 450, 0, a=rough, alpha=snow, const_b=0.6)
        metal = g.lerp(x + 450, -300, a=me_in, alpha=snow, const_b=0.0)
        snow_flat = g.op(M, x + 300, 600, snow, const_b=0.95)   # thick cover hides the detail underneath
        flatten = g.op(unreal.MaterialExpressionMax, x + 450, 600, pud, snow_flat) if pud is not None else snow_flat
        normal = g.lerp(x + 600, 300, a=no_in, b=up_n, alpha=flatten)
        if ripples:
            normal = g.unary(unreal.MaterialExpressionNormalize, x + 900, 300,
                             g.op(unreal.MaterialExpressionAdd, x + 750, 300, normal, ripple_n))
        sss = g.lerp(x + 450, 900, a=g.op(M, x + 300, 900, sss_in, g.lerp(x + 150, 950, alpha=wet, const_a=1.0, const_b=0.55)),
                     b=snow_col, alpha=snow)
        return {"BaseColor": color, "Metallic": metal, "Roughness": rough, "Normal": normal, "SubsurfaceColor": sss}

    low = surface(-700, wet_open, snow_open)                                   # wetness + snow only
    medium = surface(300, wet_masked, snow_masked, pud=puddle)                 # + rain mask + puddles
    high = surface(1300, wet_masked, snow_masked, pud=puddle, ripples=True)    # + ripples

    for i, name in enumerate(("BaseColor", "Metallic", "Roughness", "Normal", "SubsurfaceColor")):
        qs = g.node(unreal.MaterialExpressionQualitySwitch, 2600, -600 + i * 300)
        g.link(high[name], qs, "Default")   # High and Epic material quality
        g.link(low[name], qs, "Low")
        g.link(medium[name], qs, "Medium")
        out = g.node(unreal.MaterialExpressionFunctionOutput, 2900, -600 + i * 300, output_name=name, sort_priority=i)
        g.link(qs, out)

    L.update_material_function(mf)
    unreal.EditorAssetLibrary.save_loaded_asset(mf, False)
    return mf


def build_weather_assets(rebuild=False):
    """Create (or with ``rebuild`` regenerate) the shipped weather collection and function."""
    mpc = build_weather_collection(rebuild)
    mf = build_weather_function(rebuild)
    return {"collection": mpc.get_path_name(), "function": mf.get_path_name()}


def _fresh_function(path, rebuild, description):
    """Create a material function asset, or (with ``rebuild``) recreate it — refused while a master still uses it."""
    if rebuild and _exists(path):
        users = L.get_materials_referencing_function(unreal.load_asset(path)) or []
        still = []
        for u in users:
            p = str(u.package_name) if hasattr(u, "package_name") else u.get_path_name()
            mat = unreal.load_asset(p)
            if isinstance(mat, unreal.Material) and any(
                    str(c.get_editor_property("material_function").get_path_name()).startswith(path)
                    for c in _tagged_calls(mat)):
                still.append(p)
        if still:
            raise RuntimeError("Revert the retrofit before rebuilding (still used by %s)" % ", ".join(still))
        unreal.EditorAssetLibrary.delete_asset(path)
    mf, fresh = _create_or_load(path, unreal.MaterialFunction, unreal.MaterialFunctionFactoryNew(), False)
    if fresh:
        mf.set_editor_property("description", description)
        mf.set_editor_property("expose_to_library", True)
    return mf, fresh


def _property_inputs(g):
    """BaseColor / Metallic / Roughness / Normal function inputs with defaults (unconnected pins use them)."""
    FT = unreal.FunctionInputType

    def fin(name, kind, preview, prio, y):
        e = g.node(unreal.MaterialExpressionFunctionInput, -2600, y, input_name=name, input_type=kind,
                   use_preview_value_as_default=True, sort_priority=prio)
        d = (g.node(unreal.MaterialExpressionConstant, -2800, y, r=preview[0]) if kind == FT.FUNCTION_INPUT_SCALAR else
             g.node(unreal.MaterialExpressionConstant3Vector, -2800, y,
                    constant=unreal.LinearColor(preview[0], preview[1], preview[2], 1)))
        g.link(d, e, "Preview")
        return e

    return (fin("BaseColor", FT.FUNCTION_INPUT_VECTOR3, (0.5, 0.5, 0.5), 0, -600),
            fin("Metallic", FT.FUNCTION_INPUT_SCALAR, (0,), 1, -300),
            fin("Roughness", FT.FUNCTION_INPUT_SCALAR, (0.5,), 2, 0),
            fin("Normal", FT.FUNCTION_INPUT_VECTOR3, (0, 0, 1), 3, 300))


AGE_HLSL = r"""
const int Tier = {TIER};                      // 0 = Low material quality, 1 = Medium and above
float3 c = BC; float r = R; float m = M; float flat = 0.0;
float up = saturate(N.z);
float wall = 1.0 - up;
// Each effect: its own slider + Age x a weight, scaled by the instance's CDK_AgeAmount.
float age = A.x;
float fade    = saturate(A.y + age * 0.8) * Amount;
float grime   = saturate(A.z + age * 0.7) * Amount;
float streaks = saturate(A.w + age * 0.6) * Amount;
float moss    = saturate(B.z + age * 0.3) * Amount;
float rust    = saturate(B.w + age * 0.6) * Amount;
float dust = B.x * Amount;
float ash  = B.y * Amount;
// Foliage (set per master by the retrofit): no grime, streaks, moss or rust on leaves; sun fade becomes drying.
float fol = saturate(F);
grime *= 1.0 - fol; streaks *= 1.0 - fol; moss *= 1.0 - fol; rust *= 1.0 - fol;
float3 s = SSS;

// Sky exposure: Medium+ reads the Weather Controller's top-down capture (as the rain mask); Low uses up-facing.
float open = 0.6 + 0.4 * up;
if (Tier > 0 && Area.z > 0.0)
{
    float2 p = P.xy + N.xy * 40.0 - Area.xy;
    float2 uv = float2(p.y, -p.x) / Area.z + 0.5;
    if (all(uv >= 0.0) && all(uv <= 1.0))
    {
        float depth = Texture2DSampleLevel(Tex, TexSampler, uv, 0).a;
        open = saturate((P.z - (Area.w - depth) + 60.0) / 40.0);
    }
}
float shelter = 1.0 - open;
// Breakup noise projected in the surface's own plane (floors from above, walls along the wall) so it never smears
// into stripes; Medium+ adds a second, rotated, finer scale so the pattern doesn't visibly repeat.
float3 an = abs(N);
float2 puv = an.z > max(an.x, an.y) ? P.xy : (an.x > an.y ? P.yz : P.xz);
float n1 = Texture2DSampleLevel(NoiseTex, NoiseTexSampler, puv * 0.0011, 0).r;
if (Tier > 0)
    n1 = n1 * 0.65 + Texture2DSampleLevel(NoiseTex, NoiseTexSampler, float2(puv.y, -puv.x) * 0.0043 + 0.37, 0).r * 0.35;
float sunFace = saturate(dot(N, Sun.xyz));
float lum0 = dot(BC, float3(0.3, 0.59, 0.11));
float h = saturate(lum0 * 1.6);          // brightness as a height proxy: dark crevices are low

// Sun bleaching: sky UV fades everything exposed, faces turned to the sun most, and saturated pigments much faster
// than neutral ones (reds go pink-white first). Neutral concrete barely changes.
float lum = dot(c, float3(0.3, 0.59, 0.11));
float sat = max(c.r, max(c.g, c.b)) - min(c.r, min(c.g, c.b));
float red = saturate(c.r - max(c.g, c.b));
float bleach = saturate(fade * lerp(0.5, 1.0, open) * lerp(0.6, 1.0, sunFace) * (0.7 + 0.3 * n1) * (0.35 + 2.0 * sat));
float3 faded = lerp(lum.xxx, c, 0.1) * 1.25 + 0.1 + float3(0.0, 0.18, 0.15) * red;   // pinkish-white for reds
c = lerp(c, saturate(faded), bleach * (1.0 - fol));
// Foliage drying: leaves lose their green towards straw and brown — sun-exposed leaves and tips first (noise), the
// light through the leaf (subsurface) dries with them.
float dry = saturate(fade * lerp(0.55, 1.0, open) * (0.55 + 0.6 * n1)) * fol;
float3 straw = lerp(float3(0.36, 0.25, 0.10), float3(0.55, 0.47, 0.25), n1) * (0.55 + 1.1 * lum);
c = lerp(c, straw, dry);
s = lerp(s, straw * 1.3, dry);

// Grime: where rain doesn't wash (sheltered) + splash band along the bottom ~80 cm of walls.
float splash = wall * saturate(1.0 - (P.z - Wind.z) / 80.0);
float g = grime * saturate(shelter * 0.9 + splash) * (0.5 + 0.5 * n1);
c *= lerp(1.0, 0.45, g);
r = lerp(r, saturate(r + 0.15), g);

if (Tier > 0)
{
    // Streaks: vertically stretched noise on walls.
    float2 t = normalize(float2(-N.y, N.x) + 1e-5);
    float s = Texture2DSampleLevel(NoiseTex, NoiseTexSampler, float2(dot(P.xy, t) / 60.0, P.z / 1500.0), 0).r;
    s = saturate((s - 0.45) * 3.0) * wall * streaks;
    c *= lerp(1.0, 0.6, s);
    // Moss: grows from where water sits — ledges, wall bottoms, crevices — outwards as the amount rises; damp and
    // shaded (away from the sun), never on metal. Organic edge from the two-scale noise.
    // Darkness only hints at crevices (a dark-painted pole isn't one), and open walls never fully cover: moss creeps
    // up from the splash band and spreads over ledges.
    float growth = saturate(0.45 * up + 0.9 * splash + 0.25 * (1.0 - h)) + moss * 0.4;
    float mo = saturate(1.0 - sunFace * 1.3) * lerp(0.6, 1.0, open) * (1.0 - m)   // none on sun-baked faces
             * saturate((n1 * 0.8 + growth - 1.2) * 4.0) * saturate(moss * 3.0)
             * lerp(0.55, 1.0, saturate(up + splash));
    // Olive, not lime: low saturation, two tones from the noise, and some of the surface's own detail kept, so it reads
    // as growth on the material instead of paint (bright, hazy levels expose a saturated green to lime).
    float3 mossCol = lerp(float3(0.055, 0.065, 0.035), float3(0.10, 0.105, 0.055), n1) * (0.75 + 0.5 * saturate(lum0 * 2.0));
    c = lerp(c, mossCol, mo);
    r = lerp(r, 0.9, mo);
    flat = max(flat, mo * 0.3);
}

// Rust: rough metal only (metallic AND roughness above ~0.3), so glass and polished metal set up as "metallic" for
// reflections stay clean; heavier where sheltered and damp.
float rn = Tier > 0 ? saturate((n1 - 0.3) * 2.0) : 0.7;
float ru = rust * saturate((M - 0.3) * 3.0) * saturate((R - 0.3) * 4.0) * rn * (0.5 + 0.5 * shelter);
c = lerp(c, float3(0.32, 0.12, 0.05), ru);
r = lerp(r, 0.85, ru);
m = lerp(m, 0.0, ru);

// Dust / ash build up: fill low spots (dark crevices) first, then cover high points and steeper faces as the amount
// rises; more on the side turned away from the wind. Thick cover hides the detail underneath; a soft, slightly
// shaded rim where it thins out reads as depth.
float lee = 0.75 + 0.25 * saturate(-dot(N.xy, Wind.xy));
float du = saturate((dust * 1.5 - (1.0 - up * lee) * 1.2 + (0.5 - h) * 0.6 + (n1 - 0.5) * 0.25) * 4.0) * saturate(dust * 4.0);
float as = saturate((ash * 1.5 - (1.0 - up * lee) * 1.2 + (0.5 - h) * 0.6 + (n1 - 0.5) * 0.25) * 4.0) * saturate(ash * 4.0);
float rim = saturate(max(du, as) * (1.0 - max(du, as)) * 4.0);
c = lerp(c, float3(0.52, 0.44, 0.33), du); r = lerp(r, 0.85, du); m = lerp(m, 0.0, du);
c = lerp(c, float3(0.07, 0.07, 0.07), as); r = lerp(r, 0.9, as); m = lerp(m, 0.0, as);
s = lerp(lerp(s, float3(0.52, 0.44, 0.33), du), float3(0.05, 0.05, 0.05), as);
c *= 1.0 - 0.18 * rim;
flat = max(flat, max(du, as) * 0.95);
{RETURN}
"""


def build_age_function(rebuild=False):
    """Build ``MF_CDK_Age``: sun fade, grime (sheltered + splash band), streaks, moss, rust, dust, ash, driven by
    MPC AgeA/AgeB/SunDirection/Wind (Weather Controller) and the shared top-down capture as a sky-exposure map.
    Quality Switch: Low = fade, splash grime, flat rust, dust, ash (one noise sample); Medium+ = + sky mask,
    sheltered grime, streaks, moss, rust breakup. Per-instance ``CDK_AgeAmount`` (0 = keep as new)."""
    mpc = build_weather_collection()
    mf, fresh = _fresh_function(AGE_FUNCTION, rebuild, "CoDevKit Retrofit: surface age — sun fade, grime, streaks, "
                                "moss, rust, dust, ash. Pins named after material properties.")
    if not fresh:
        return mf
    g = _Graph(mf)
    bc_in, me_in, ro_in, no_in = _property_inputs(g)
    FT = unreal.FunctionInputType
    fol_in = g.node(unreal.MaterialExpressionFunctionInput, -2600, 600, input_name="Foliage", input_type=FT.FUNCTION_INPUT_SCALAR,
                    use_preview_value_as_default=True, sort_priority=4)
    g.link(g.node(unreal.MaterialExpressionConstant, -2800, 600, r=0.0), fol_in, "Preview")
    sss_in = g.node(unreal.MaterialExpressionFunctionInput, -2600, 900, input_name="SubsurfaceColor",
                    input_type=FT.FUNCTION_INPUT_VECTOR3, use_preview_value_as_default=True, sort_priority=5)
    g.link(g.node(unreal.MaterialExpressionConstant3Vector, -2800, 900, constant=unreal.LinearColor(1, 1, 1, 1)), sss_in, "Preview")
    wpos = g.node(unreal.MaterialExpressionWorldPosition, -2400, 700)
    # Two-sided sign: the back face of a two-sided leaf faces the other way.
    vn = g.op(unreal.MaterialExpressionMultiply, -2400, 850, g.node(unreal.MaterialExpressionVertexNormalWS, -2600, 850),
              g.node(unreal.MaterialExpressionTwoSidedSign, -2600, 950))
    params = [g.mpc(-2400, 1000 + i * 150, mpc, n) for i, n in enumerate(("AgeA", "AgeB", "SunDirection", "Wind",
                                                                           "RainMaskArea"))]
    amount = g.node(unreal.MaterialExpressionScalarParameter, -2400, 1800, parameter_name="CDK_AgeAmount",
                    default_value=1.0, group="CDK Age", sort_priority=0)
    rt = g.node(unreal.MaterialExpressionTextureObject, -2400, 1950, texture=build_rain_mask_target(),
                sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR)
    noise = g.node(unreal.MaterialExpressionTextureObject, -2400, 2100, texture=unreal.load_asset(NOISE_TEXTURE),
                   sampler_type=unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_GRAYSCALE)
    names = ["BC", "R", "M", "P", "N", "A", "B", "Sun", "Wind", "Area", "Amount", "Tex", "NoiseTex", "F", "SSS"]
    sources = [bc_in, ro_in, me_in, wpos, vn] + params + [amount, rt, noise, fol_in, sss_in]
    CT = unreal.CustomMaterialOutputType
    up_n = g.node(unreal.MaterialExpressionConstant3Vector, -400, 450, constant=unreal.LinearColor(0, 0, 1, 1))

    def tier(tier_id, y):
        code = AGE_HLSL.replace("{TIER}", str(tier_id))
        c1 = _custom(g, -1200, y, "CDK age (colour, roughness) tier %d" % tier_id, CT.CMOT_FLOAT4, names, sources,
                     code.replace("{RETURN}", "return float4(c, r);"))
        c2 = _custom(g, -1200, y + 300, "CDK age (metallic, flatten) tier %d" % tier_id, CT.CMOT_FLOAT2, names, sources,
                     code.replace("{RETURN}", "return float2(m, flat);"))
        c3 = _custom(g, -1200, y + 600, "CDK age (subsurface) tier %d" % tier_id, CT.CMOT_FLOAT3, names, sources,
                     code.replace("{RETURN}", "return s;"))
        normal = g.lerp(-600, y + 300, a=no_in, b=up_n, alpha=g.mask(-800, y + 350, c2, g=True))
        return {"BaseColor": g.mask(-800, y - 50, c1, r=True, g=True, b=True), "Roughness": g.mask(-800, y + 50, c1, a=True),
                "Metallic": g.mask(-800, y + 250, c2, r=True), "Normal": normal, "SubsurfaceColor": c3}

    low = tier(0, -900)
    full = tier(1, 300)
    for i, name in enumerate(("BaseColor", "Metallic", "Roughness", "Normal", "SubsurfaceColor")):
        qs = g.node(unreal.MaterialExpressionQualitySwitch, 0, -600 + i * 300)
        g.link(full[name], qs, "Default")
        g.link(low[name], qs, "Low")
        out = g.node(unreal.MaterialExpressionFunctionOutput, 300, -600 + i * 300, output_name=name, sort_priority=i)
        g.link(qs, out)
    L.update_material_function(mf)
    unreal.EditorAssetLibrary.save_loaded_asset(mf, False)
    return mf


def build_feature_assets(feature, rebuild=False):
    if feature == "age":
        build_weather_collection(rebuild)
        return {"function": build_age_function(rebuild).get_path_name()}
    return build_weather_assets(rebuild)


# ----------------------------------------------------------------------------------------------- injection

# ----------------------------------------------------------------------------------------------- property access
# A master either feeds its properties directly (BaseColor, Roughness… pins) or, with "Use Material Attributes", one
# MaterialAttributes pin. For the second kind CoDevKit inserts a tagged adapter — BreakMaterialAttributes fed by the
# original source, every attribute passed straight through to a MakeMaterialAttributes on the material — and the
# Make node's inputs then play the role of the property pins. With no feature left, the adapter is taken out again.

MA_BREAK, MA_MAKE = TAG_PREFIX + "ma_break", TAG_PREFIX + "ma_make"
MP_MA = unreal.MaterialProperty.MP_MATERIAL_ATTRIBUTES


def _uses_ma(mat):
    return bool(mat.get_editor_property("use_material_attributes"))


def _ma_adapter(mat):
    brk = make = None
    for e in L.get_material_expressions(mat):
        d = str(e.get_editor_property("desc") or "")
        if d == MA_BREAK:
            brk = e
        elif d == MA_MAKE:
            make = e
    return brk, make


def _ensure_ma_adapter(mat, x):
    brk, make = _ma_adapter(mat)
    if make:
        return brk, make
    src = L.get_material_property_input_node(mat, MP_MA)
    if src is None:
        raise RuntimeError("Material Attributes master with nothing connected")
    out = L.get_material_property_input_node_output_name(mat, MP_MA)
    brk = L.create_material_expression(mat, unreal.MaterialExpressionBreakMaterialAttributes, x, 0)
    brk.set_editor_property("desc", MA_BREAK)
    make = L.create_material_expression(mat, unreal.MaterialExpressionMakeMaterialAttributes, x + 900, 0)
    make.set_editor_property("desc", MA_MAKE)
    L.connect_material_expressions(src, out, brk, "")
    for name in L.get_material_expression_input_names(make):     # pass every attribute through unchanged
        L.connect_material_expressions(brk, str(name), make, str(name))
    L.connect_material_property(make, "", MP_MA)
    return brk, make


def _drop_ma_adapter(mat):
    brk, make = _ma_adapter(mat)
    if not make:
        return
    src = L.get_inputs_for_material_expression(mat, brk)[0] if brk else None
    if src:
        L.connect_material_property(src, L.get_input_node_output_name_for_material_expression(brk, src), MP_MA)
    for e in (make, brk):
        if e:
            L.delete_material_expression(mat, e)


def _prop_source(mat, pin):
    """(expression, output name) feeding property ``pin`` (directly or through the attributes adapter), or None."""
    if _uses_ma(mat):
        _, make = _ma_adapter(mat)
        return _input_source(mat, make, pin) if make else None
    src = L.get_material_property_input_node(mat, PROPERTIES[pin])
    return (src, L.get_material_property_input_node_output_name(mat, PROPERTIES[pin])) if src else None


def _prop_connect(mat, pin, expr, out):
    if _uses_ma(mat):
        L.connect_material_expressions(expr, out, _ma_adapter(mat)[1], pin)
    else:
        L.connect_material_property(expr, out, PROPERTIES[pin])


_PIXEL_NORMAL_CLASSES = ("MaterialExpressionPixelNormalWS", "MaterialExpressionFresnel")
_FOLIAGE_WORDS = ("foliage", "leaf", "leaves", "plant", "grass", "tree", "bush", "branch", "ivy", "fern", "shrub", "vine",
                  "flower", "palm", "cedar", "pine", "elm", "oak", "birch", "fig", "bamboo", "poplar", "weed", "moss",
                  "hedge", "reed", "lily", "sapling")


def _plant_words(name):
    import re
    words = [w.lower() for w in re.split(r"[_\W\d]+|(?<=[a-z])(?=[A-Z])", name) if w]
    return any(w.startswith(f) for w in words for f in _FOLIAGE_WORDS)


def _child_instance_names(mat):
    reg = unreal.AssetRegistryHelpers.get_asset_registry()
    pkg = mat.get_outermost().get_name()
    names = []
    for ref in reg.get_referencers(pkg, unreal.AssetRegistryDependencyOptions(include_hard_package_references=True)) or []:
        for ad in reg.get_assets_by_package_name(ref):
            if str(ad.asset_class_path.asset_name) == "MaterialInstanceConstant":
                names.append(str(ad.asset_name))
    return names


def is_foliage(mat):
    """Foliage master — the default of its ``CDK_Foliage`` parameter (instances can override it). Evidence, in order:
    a plant word in the master's name (whole words: "StreetProps" isn't a tree, "ElmTrees" is); else foliage/subsurface
    shading **and** at least half of its instances named like plants. Shading alone isn't enough — packs use two-sided
    foliage shading for tables, lamps and wire fences (Abandoned City). Weather and age then skip puddles/ripples, grime,
    streaks, moss and rust, turn sun fade into drying, and drive the subsurface colour."""
    if _plant_words(mat.get_name()):
        return True
    shading = _enum(mat.get_editor_property("shading_model")).upper()
    if "FOLIAGE" not in shading and "SUBSURFACE" not in shading:
        return False
    kids = _child_instance_names(mat)
    return not kids or sum(1 for k in kids if _plant_words(k)) * 2 >= len(kids)


def _uses_pixel_normal(mat, _seen=None):
    """True if the graph (or a function it calls, recursively) reads the final pixel normal: PixelNormalWS, or a Fresnel
    without its own normal. Such a master can't take a Normal output that depends on its other attributes (snow/dust
    soften normals using base colour), or the Normal would depend on itself — the material then fails to compile and
    renders the default material in game."""
    seen = _seen if _seen is not None else set()
    exprs = L.get_material_function_expressions(mat) if isinstance(mat, unreal.MaterialFunction) else L.get_material_expressions(mat)
    for e in exprs:
        cls = e.get_class().get_name()
        if cls == "MaterialExpressionPixelNormalWS":
            return True
        if cls == "MaterialExpressionFresnel":
            owner = mat if isinstance(mat, unreal.Material) else None
            ins = L.get_inputs_for_material_expression(owner, e) if owner else []
            names = [str(n) for n in L.get_material_expression_input_names(e)]
            if not owner or not any(s for n, s in zip(names, ins) if n == "Normal"):
                return True
        if isinstance(e, unreal.MaterialExpressionMaterialFunctionCall) and not str(e.get_editor_property("desc") or "").startswith(TAG_PREFIX):
            f = e.get_editor_property("material_function")
            if f and f.get_path_name() not in seen:
                seen.add(f.get_path_name())
                if _uses_pixel_normal(f, seen):
                    return True
    return False


def collections_used(mat, _seen=None):
    """Material Parameter Collections a graph references, every branch and called function included (the feature
    functions themselves excluded). UE allows a material at most 2; the retrofit adds MPC_CDK_Weather."""
    seen = _seen if _seen is not None else set()
    found = set()
    exprs = L.get_material_function_expressions(mat) if isinstance(mat, unreal.MaterialFunction) else L.get_material_expressions(mat)
    for e in exprs:
        if isinstance(e, unreal.MaterialExpressionCollectionParameter):
            c = e.get_editor_property("collection")
            if c:
                found.add(c.get_path_name())
        elif isinstance(e, unreal.MaterialExpressionMaterialFunctionCall) and not str(e.get_editor_property("desc") or "").startswith(TAG_PREFIX):
            f = e.get_editor_property("material_function")
            if f and f.get_path_name() not in seen:
                seen.add(f.get_path_name())
                found |= collections_used(f, seen)
    return found


def _function_pins(mf):
    """(inputs, outputs) pin names of a material function, in pin order."""
    ins, outs = [], []
    for e in L.get_material_function_expressions(mf) if hasattr(L, "get_material_function_expressions") else []:
        if isinstance(e, unreal.MaterialExpressionFunctionInput):
            ins.append((e.get_editor_property("sort_priority"), str(e.get_editor_property("input_name"))))
        elif isinstance(e, unreal.MaterialExpressionFunctionOutput):
            outs.append((e.get_editor_property("sort_priority"), str(e.get_editor_property("output_name"))))
    return [n for _, n in sorted(ins)], [n for _, n in sorted(outs)]


def _tagged_calls(mat, feature=None):
    calls = []
    for e in L.get_material_expressions(mat):
        if isinstance(e, unreal.MaterialExpressionMaterialFunctionCall):
            desc = str(e.get_editor_property("desc") or "")
            if desc.startswith(TAG_PREFIX) and (feature is None or desc == TAG_PREFIX + feature):
                calls.append(e)
    return calls


def _enum(v):
    return str(v).split(".")[-1].split(":")[0].strip("<> ")


def check(mat, feature):
    """Return (eligible, reason, details) for injecting ``feature`` into master ``mat``."""
    mf = unreal.load_asset(FEATURES[feature]["function"])
    ins, outs = _function_pins(mf)
    if len(set(outs)) != len(outs) or len(set(ins)) != len(ins):
        return False, "function has duplicate pin names (rebuild it)", {"material": mat.get_path_name()}
    info = {"material": mat.get_path_name(), "blend_mode": _enum(mat.get_editor_property("blend_mode")),
            "domain": _enum(mat.get_editor_property("material_domain")), "function_inputs": ins, "function_outputs": outs}
    if _tagged_calls(mat, feature):
        return False, "already retrofitted", info
    if not isinstance(mat, unreal.Material):
        return False, "not a master material", info
    if info["domain"] != "MD_SURFACE":
        return False, "domain %s (only surface materials)" % info["domain"], info
    if info["blend_mode"] not in ("BLEND_OPAQUE", "BLEND_MASKED"):
        return False, "blend mode %s (retrofits are for opaque/masked surfaces)" % info["blend_mode"], info
    shading = _enum(mat.get_editor_property("shading_model"))
    info["shading_model"] = shading
    if shading in ("MSM_UNLIT",):
        return False, "unlit", info
    mpcs = collections_used(mat) - {unreal.load_asset(WEATHER_COLLECTION).get_path_name()}
    info["parameter_collections"] = sorted(mpcs)
    if len(mpcs) >= 2:
        return False, "already references %d Material Parameter Collections (UE allows 2; the retrofit needs one)" % len(mpcs), info
    info["normal_kept"] = _uses_pixel_normal(mat)   # its colour/specular read the pixel normal: Normal left as authored
    info["foliage"] = is_foliage(mat)
    if _uses_ma(mat):
        info["material_attributes"] = True
        if L.get_material_property_input_node(mat, MP_MA) is None:
            return False, "Material Attributes pin not connected", info
        info["routes"] = [{"property": p, "source": "MaterialAttributes", "source_output": p} for p in outs if p in PROPERTIES]
        return True, "", info
    routes = []
    for pin in outs:
        prop = PROPERTIES.get(pin)
        if prop is None:
            continue
        src = L.get_material_property_input_node(mat, prop)
        routes.append({"property": pin, "source": src.get_name() if src else None,
                       "source_output": L.get_material_property_input_node_output_name(mat, prop) if src else None})
    info["routes"] = routes
    if not any(r["source"] for r in routes):
        return False, "none of the function's properties are connected", info
    return True, "", info


def inject(mat, feature):
    """Insert the feature's function call between each property and its current source. Returns the call."""
    mf = unreal.load_asset(FEATURES[feature]["function"])
    ins, outs = _function_pins(mf)
    # Place the call to the right of the graph's existing nodes, near the result node.
    xs = [L.get_material_expression_node_position(e)[0] for e in L.get_material_expressions(mat)] or [0]
    call = L.create_material_expression(mat, unreal.MaterialExpressionMaterialFunctionCall, max(xs) + 400, 0)
    if not call.set_material_function(mf):
        raise RuntimeError("set_material_function failed for " + mf.get_path_name())
    call.set_editor_property("desc", TAG_PREFIX + feature)
    if len(set(outs)) != len(outs) or len(set(ins)) != len(ins):
        raise RuntimeError("%s has duplicate pin names %s / %s — rebuild it" % (mf.get_path_name(), ins, outs))
    if _uses_ma(mat):
        _ensure_ma_adapter(mat, max(xs) + 400)
        call.set_editor_property("material_expression_editor_x", max(xs) + 850)
    keep_normal = _uses_pixel_normal(mat)   # read the normal, but leave the master's Normal as authored
    foliage = is_foliage(mat)
    if "Foliage" in ins:
        # A parameter, not a constant: the detected default is per master, any instance can switch it (a trunk under a
        # plant master, a hedge under a prop master).
        flag = L.create_material_expression(mat, unreal.MaterialExpressionScalarParameter, max(xs) + 200, 600)
        flag.set_editor_property("parameter_name", "CDK_Foliage")
        flag.set_editor_property("default_value", 1.0 if foliage else 0.0)
        flag.set_editor_property("group", "CDK Weather")
        flag.set_editor_property("desc", TAG_PREFIX + feature + ":foliage")
        L.connect_material_expressions(flag, "", call, "Foliage")
    for pin in outs:
        prop = PROPERTIES.get(pin)
        if prop is None or (pin in FOLIAGE_ONLY_PINS and not foliage and not "FOLIAGE" in _enum(mat.get_editor_property("shading_model")).upper()):
            continue
        if pin == "Normal" and keep_normal:
            s = _prop_source(mat, pin)
            if s and pin in ins:
                L.connect_material_expressions(s[0], s[1], call, pin)
            continue
        s = _prop_source(mat, pin)
        src, out = s if s else (None, "")
        consumer = None   # None = the material property; else (call, pin) of a CoDevKit call above us
        # Go underneath features that belong above this one (layer order: age below weather, so wet and snow cover
        # aged surfaces), regardless of which was applied first.
        my_layer = FEATURES[feature].get("layer", 0)
        while src is not None and _is_tagged_call(src) and src != call and _layer_of(src) > my_layer:
            below = _input_source(mat, src, pin)
            consumer = (src, pin)
            src, out = below if below else (None, "")
        if src is not None and src != call and pin in ins:
            L.connect_material_expressions(src, out, call, pin)
        if consumer:
            L.connect_material_expressions(call, pin, consumer[0], consumer[1])
        else:
            _prop_connect(mat, pin, call, pin)
    return call


def _is_tagged_call(e):
    return (isinstance(e, unreal.MaterialExpressionMaterialFunctionCall)
            and str(e.get_editor_property("desc") or "").startswith(TAG_PREFIX))


def _input_source(mat, call, pin):
    """(expression, output name) connected to ``pin`` of a function call, or None."""
    for name, src in zip(L.get_material_expression_input_names(call), L.get_inputs_for_material_expression(mat, call)):
        if str(name) == pin and src:
            return src, L.get_input_node_output_name_for_material_expression(call, src)
    return None


def remove(mat, feature):
    """Undo ``inject``: reconnect what fed the call to whatever it fed (a property or another CoDevKit call) and
    delete the tagged call(s). Works whether the feature sits directly on the properties or under another feature."""
    removed = 0
    for call in _tagged_calls(mat, feature):
        source = {}
        for name in L.get_material_expression_input_names(call):
            s = _input_source(mat, call, str(name))
            if s:
                source[str(name)] = s
        for pin, prop in PROPERTIES.items():
            cur = _prop_source(mat, pin)
            if cur and cur[0] == call:
                if pin in source:
                    _prop_connect(mat, pin, source[pin][0], source[pin][1])
                elif _uses_ma(mat):
                    brk = _ma_adapter(mat)[0]
                    L.connect_material_expressions(brk, pin, _ma_adapter(mat)[1], pin)
                else:
                    L.disconnect_material_property(mat, prop)
        for other in _tagged_calls(mat):          # calls this one fed (it was inserted beneath them)
            if other == call:
                continue
            for name, s in zip(L.get_material_expression_input_names(other), L.get_inputs_for_material_expression(mat, other)):
                if s == call and str(name) in source:
                    L.connect_material_expressions(source[str(name)][0], source[str(name)][1], other, str(name))
        L.delete_material_expression(mat, call)
        removed += 1
    for e in list(L.get_material_expressions(mat)):          # the feature's foliage flag constant
        if str(e.get_editor_property("desc") or "") == TAG_PREFIX + feature + ":foliage":
            L.delete_material_expression(mat, e)
    if removed and _uses_ma(mat) and not _tagged_calls(mat):
        _drop_ma_adapter(mat)      # last feature gone: the master is exactly as it was
    return removed


# ----------------------------------------------------------------------------------------------- run

def _uasset_path(asset_path):
    pkg = asset_path.split(".", 1)[0]
    if not pkg.startswith("/Game/"):
        return None
    return os.path.normpath(os.path.join(unreal.Paths.project_content_dir(), pkg[len("/Game/"):] + ".uasset"))


def masters_for_map(map_path, budget):
    """Base (master) materials used by a level, within the budget's content roots."""
    from .audit import collect as collect_mod
    data = collect_mod.collect(budget, map_path=map_path)
    roots = budget.get("scope", {}).get("content_roots", ["/Game"])
    paths = {m.get("base") for m in data.materials.values() if m.get("base")}
    return sorted(p for p in paths if any(p.startswith(r + "/") for r in roots))


def run(feature="weather", map_path=None, materials=None, dry_run=True, revert=False, label=None,
        budget_path=None, out_dir=None):
    if feature not in FEATURES:
        raise ValueError("unknown feature %r (have %s)" % (feature, ", ".join(FEATURES)))
    budget, _ = budget_mod.load(extra_path=budget_path)
    t0 = time.time()
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    label = label or ("retrofit_%s%s" % (feature, "_revert" if revert else ""))
    out_dir = out_dir or os.path.join(unreal.Paths.project_saved_dir(), "CoDevKit", "Retrofit")
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)

    if not dry_run and not revert:
        build_feature_assets(feature)
    paths = list(materials or []) or masters_for_map(map_path, budget)

    results, swap = [], []
    backup_dir = os.path.join(out_dir, "Backup", "%s_%s" % (label, stamp))
    for path in paths:
        mat = unreal.load_asset(path)
        entry = {"material": path}
        if mat is None:
            entry.update(status="skipped", reason="not found")
            results.append(entry)
            continue
        if revert:
            n = len(_tagged_calls(mat, feature))
            entry.update(status="reverted" if n else "skipped", reason="" if n else "not retrofitted")
            if n and not dry_run:
                remove(mat, feature)
                L.recompile_material(mat)
                unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
            results.append(entry)
            continue
        if not _exists(FEATURES[feature]["function"]):
            entry.update(status="eligible?", reason="function asset not built yet (apply builds it)")
            results.append(entry)
            continue
        ok, reason, info = check(mat, feature)
        entry.update(info)
        entry["children"] = len(L.get_child_instances(mat) or [])
        if not ok:
            entry.update(status="skipped", reason=reason)
            results.append(entry)
            continue
        entry["status"] = "would retrofit" if dry_run else "retrofitted"
        if not dry_run:
            src_file = _uasset_path(path)
            if src_file and os.path.isfile(src_file):
                dst = os.path.join(backup_dir, os.path.relpath(src_file, unreal.Paths.project_content_dir()))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src_file, dst)
                entry["backup"] = dst
            inject(mat, feature)
            L.recompile_material(mat)
            unreal.EditorAssetLibrary.save_loaded_asset(mat, False)
            if entry.get("backup"):
                swap.append({"target": os.path.abspath(src_file), "alt": os.path.abspath(entry["backup"])})
        results.append(entry)

    swap_path = None
    if swap:
        swap_path = os.path.join(backup_dir, "swap.json")
        with open(swap_path, "w", encoding="utf-8") as f:
            json.dump({"note": "RunBenchmark.ps1 -AltSwap: B runs use 'alt' (original) files in place of 'target'",
                       "files": swap}, f, indent=2)

    report = {
        "schema": 1, "tool": "CoDevKit", "kind": "retrofit", "feature": feature, "label": label, "timestamp": stamp,
        "dry_run": dry_run, "revert": revert, "map": map_path, "function": FEATURES[feature]["function"],
        "summary": {s: sum(1 for r in results if r["status"] == s) for s in sorted({r["status"] for r in results})},
        "materials": results, "swap_manifest": swap_path, "elapsed_s": round(time.time() - t0, 2),
    }
    base = os.path.join(out_dir, "%s_%s" % (label, stamp))
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    with open(base + ".md", "w", encoding="utf-8") as f:
        f.write(to_markdown(report))
    report["report_paths"] = {"json": base + ".json", "md": base + ".md"}
    return report


def to_markdown(r):
    lines = ["# CoDevKit Retrofit — %s%s" % (r["feature"], " (revert)" if r["revert"] else ""), "",
             "%s · %s · function `%s`" % ("dry run" if r["dry_run"] else "applied", r["timestamp"], r["function"]), "",
             "Summary: " + ", ".join("%s %d" % kv for kv in r["summary"].items()), "",
             "| Material | Status | Children | Rerouted | Reason |", "|---|---|---|---|---|"]
    for m in r["materials"]:
        routed = ", ".join(x["property"] for x in m.get("routes", []) if x["source"])
        lines.append("| `%s` | %s | %s | %s | %s |" % (m["material"].split(".")[0], m["status"], m.get("children", ""),
                                                      routed, m.get("reason", "")))
    if r.get("swap_manifest"):
        lines += ["", "Backups + swap manifest: `%s`" % r["swap_manifest"]]
    return "\n".join(lines) + "\n"
