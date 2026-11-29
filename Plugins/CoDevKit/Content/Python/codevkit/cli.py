"""Command-line entry point, run inside a headless editor (commandlet).

    UnrealEditor-Cmd.exe <Project>.uproject -run=pythonscript
        -script="<Plugin>/Content/Python/codevkit/cli.py audit --map /Game/Maps/City --label ci"

Writes the reports and a one-line machine-readable status to the log:
    CODEVKIT_RESULT {"command": "audit", "errors": N, "warnings": N, "json": "...", ...}
``Scripts/RunAudit.ps1`` wraps this and turns the result into an exit code.
"""

import argparse
import json
import os
import sys

# Allow running as a file (-script=.../cli.py) as well as a module.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import codevkit  # noqa: E402


def main(argv):
    parser = argparse.ArgumentParser(prog="codevkit")
    sub = parser.add_subparsers(dest="command")

    p_audit = sub.add_parser("audit", help="Audit a level against the budget")
    p_audit.add_argument("--map", help="Map to load, e.g. /Game/Maps/City (default: the startup map)")
    p_audit.add_argument("--label", default="audit")
    p_audit.add_argument("--budget", help="Extra budget JSON merged over defaults + project budget")
    p_audit.add_argument("--out", help="Output folder (default <Project>/Saved/CoDevKit/Audit)")

    p_fix = sub.add_parser("fix", help="Run a content fix (dry run by default)")
    p_fix.add_argument("fix", choices=["instancing", "empty_actors", "lights", "legacy_lighting", "decals",
                                       "texture_max_size", "material_overrides", "nanite_translucent", "foliage",
                                       "default_materials", "material_usage"])
    p_fix.add_argument("--map")
    p_fix.add_argument("--option", help="nanite_translucent: nanite_off (default) or masked")
    p_fix.add_argument("--revert", help="asset fixes: report JSON whose changes to undo")
    p_fix.add_argument("--out-map", help="Write the result to this copy of the map (default <map>_CDK)")
    p_fix.add_argument("--in-place", action="store_true", help="Modify and save the source map itself")
    p_fix.add_argument("--apply", action="store_true", help="Apply (default is a dry run)")
    p_fix.add_argument("--overwrite", action="store_true", help="Replace an existing --out-map")
    p_fix.add_argument("--label")
    p_fix.add_argument("--budget")

    p_rf = sub.add_parser("retrofit", help="Inject a shared material function into masters (dry run by default)")
    p_rf.add_argument("feature", choices=["weather", "age"])
    p_rf.add_argument("--map", help="Retrofit the master materials this map uses")
    p_rf.add_argument("--material", action="append", help="Master material path (repeatable); overrides --map")
    p_rf.add_argument("--apply", action="store_true")
    p_rf.add_argument("--revert", action="store_true", help="Remove the injected function instead")
    p_rf.add_argument("--build-assets", action="store_true", help="(Re)build the shipped function/collection only")
    p_rf.add_argument("--label")
    p_rf.add_argument("--budget")

    p_val = sub.add_parser("validate", help="Validate assets against the budget (CI); JSON + Markdown + JUnit XML")
    p_val.add_argument("--path", action="append", help="Content path to validate (repeatable; default: budget content roots)")
    p_val.add_argument("--label", default="validate")
    p_val.add_argument("--fail-on", choices=["error", "warning", "never"], default="error")

    args = parser.parse_args(argv)
    if args.command == "validate":
        r = codevkit.validate.run(args.path, label=args.label, fail_on=args.fail_on)
        print("CODEVKIT_RESULT " + json.dumps({"command": "validate", "assets": r["assets"], "counts": r["counts"],
                                               "failed": r["failed"], **r["report_paths"]}))
        return 0
    if args.command == "retrofit":
        if args.build_assets:
            print("CODEVKIT_RESULT " + json.dumps({"command": "retrofit", "built": codevkit.retrofit.build_feature_assets(args.feature, rebuild=True)}))
            return 0
        r = codevkit.retrofit.run(args.feature, map_path=args.map, materials=args.material, dry_run=not args.apply,
                                  revert=args.revert, label=args.label, budget_path=args.budget)
        print("CODEVKIT_RESULT " + json.dumps({"command": "retrofit", "feature": r["feature"], "dry_run": r["dry_run"],
                                               "revert": r["revert"], "summary": r["summary"],
                                               "swap_manifest": r["swap_manifest"], **r["report_paths"]}))
        return 0
    asset_fixes = {"texture_max_size": "fix_textures", "material_overrides": "fix_overrides",
                   "nanite_translucent": "fix_nanite", "foliage": "fix_foliage", "default_materials": "fix_slots",
                   "material_usage": "fix_usage"}
    if args.command == "fix" and args.fix in asset_fixes:
        mod = getattr(codevkit, asset_fixes[args.fix])
        if args.revert:
            r = mod.revert(args.revert, dry_run=not args.apply)
        else:
            if not args.map:
                parser.error("--map is required")
            extra = {"option": args.option} if args.fix == "nanite_translucent" and args.option else {}
            r = mod.run(args.map, dry_run=not args.apply, label=args.label, budget_path=args.budget, **extra)
        print("CODEVKIT_RESULT " + json.dumps({"command": "fix", "fix": r["fix"], "dry_run": r["dry_run"],
                                               "swap_manifest": r["swap_manifest"], **r["report_paths"]}))
        return 0
    if args.command == "fix" and not args.map:
        parser.error("--map is required for this fix")
    if args.command == "fix":
        out_map = None if args.in_place else (args.out_map or args.map + "_CDK")
        result = codevkit.fix.run(args.fix, map_path=args.map, out_map=out_map, dry_run=not args.apply,
                                  overwrite=args.overwrite, label=args.label, budget_path=args.budget)
        print("CODEVKIT_RESULT " + json.dumps({"command": "fix", "fix": args.fix, "dry_run": result["dry_run"],
                                               "target_map": result["target_map"], "saved": result["saved"],
                                               "actors_before": result["actors_before"], "actors_after": result["actors_after"],
                                               **result["report_paths"]}))
        return 0
    if args.command == "audit":
        result = codevkit.audit.run(map_path=args.map, label=args.label, budget_path=args.budget, out_dir=args.out)
        status = {
            "command": "audit",
            "map": result["map"],
            "errors": result["summary"]["errors"],
            "warnings": result["summary"]["warnings"],
            "info": result["summary"]["info"],
            "json": result["report_paths"]["json"],
            "md": result["report_paths"]["md"],
            "html": result["report_paths"]["html"],
        }
        print("CODEVKIT_RESULT " + json.dumps(status))
        return 0
    parser.print_help()
    return 2


# Unreal's -script= runner executes the file without setting __name__ to "__main__";
# an imported module (codevkit.cli) always has __package__ set, a file run directly doesn't.
if __name__ == "__main__" or not __package__:
    main(sys.argv[1:])
