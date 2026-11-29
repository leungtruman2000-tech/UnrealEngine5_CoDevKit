"""CoDevKit — co-dev technical art toolkit (editor Python package).

Unreal adds ``<Plugin>/Content/Python`` to ``sys.path`` when the plugin is enabled, so this
package is importable from the editor's Python console, Editor Utility Widgets, commandlets
and the CoDevKitMCP bridge::

    import codevkit
    codevkit.bench.pilot("BENCH_01_HeroStreet")

Modules
-------
audit     Audit a level and the assets it uses against the budget → JSON/Markdown/HTML report.
budget    Load/merge/validate budget files.
report    Report writers.
compare   Benchmark run-set and audit comparisons with a noise-aware significance rule.
profile   Per-shot analysis of benchmark CSV profiler captures (GPU passes, memory, PSO hitches).
bench     Benchmark camera helpers (pilot the viewport through a benchmark camera).
textures  Parse and summarise ``ListTextures`` output.
fix       Safe content fixes (instancing, empty actors): dry run, map copy, transaction, report.
fix_nanite    Nanite meshes with translucent materials: Nanite off, or masked materials (asset fix, option).
fix_overrides Replace material-instance base-property overrides with child masters (asset fix).
fix_textures  Cap oversized textures / make them stream (asset fix: backup, swap manifest, revert).
assets    Backup + swap-manifest helpers for fixes that change shared assets in place.
validate  The audit's asset rules per asset: Data Validation on save (C++ validator) and CI (JUnit).
retrofit  Inject a shared material function (weather) into existing masters: dry run, backup, revert, report.
cli       Command-line entry point for headless runs (commandlet).

See ``Plugins/CoDevKit/Docs`` for the full documentation.
"""

__version__ = "0.15.0"

from . import audit, budget, compare, profile, report, textures  # noqa: E402,F401  (importable without the editor)

try:  # editor-only helpers
    from . import assets, bench, fix, fix_foliage, fix_nanite, fix_overrides, fix_scene, fix_slots, fix_textures, fix_usage, panel, retrofit, validate  # noqa: F401
except ImportError:  # running outside Unreal (e.g. python -m codevkit.textures)
    assets = bench = fix = fix_nanite = fix_overrides = fix_textures = panel = retrofit = validate = None
