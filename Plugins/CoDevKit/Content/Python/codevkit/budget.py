"""Budget loading: plugin defaults merged with a per-project override.

Resolution order (later wins, dictionaries merge recursively, lists replace):
1. ``Plugins/CoDevKit/Budgets/Default.json``
2. ``<Project>/Config/CoDevKit/Budget.json`` (optional)
3. An explicit file passed to :func:`load` (optional)

Pure Python except :func:`project_dir` / :func:`plugin_dir`, which use ``unreal`` when available.
"""

import copy
import fnmatch
import json
import os

SCHEMA_VERSION = 1
SEVERITIES = ("error", "warning", "info")


def plugin_dir():
    """Absolute path of the CoDevKit plugin folder."""
    here = os.path.dirname(os.path.abspath(__file__))
    # .../CoDevKit/Content/Python/codevkit -> .../CoDevKit
    return os.path.normpath(os.path.join(here, "..", "..", ".."))


def project_dir():
    """Absolute path of the current project folder (needs ``unreal``)."""
    import unreal
    return os.path.normpath(unreal.Paths.convert_relative_path_to_full(unreal.Paths.project_dir()))


def default_budget_path():
    return os.path.join(plugin_dir(), "Budgets", "Default.json")


def project_budget_path(project=None):
    return os.path.join(project or project_dir(), "Config", "CoDevKit", "Budget.json")


def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def merge(base, override):
    """Recursively merge ``override`` into a copy of ``base`` (dicts merge, everything else replaces)."""
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def validate(budget):
    """Return a list of problems with a merged budget (empty list = valid)."""
    problems = []
    if budget.get("schema") != SCHEMA_VERSION:
        problems.append("schema is %r, expected %d" % (budget.get("schema"), SCHEMA_VERSION))
    for rule_id, rule in budget.get("rules", {}).items():
        if not isinstance(rule, dict):
            problems.append("rule %s is not an object" % rule_id)
            continue
        if rule.get("severity", "warning") not in SEVERITIES:
            problems.append("rule %s has invalid severity %r" % (rule_id, rule.get("severity")))
    return problems


def load(project=None, extra_path=None):
    """Load the effective budget. Returns ``(budget, sources)`` where ``sources`` lists files used."""
    sources = [default_budget_path()]
    budget = _read_json(sources[0])
    for path in (project_budget_path(project) if (project or _has_unreal()) else None, extra_path):
        if path and os.path.isfile(path):
            budget = merge(budget, _read_json(path))
            sources.append(os.path.normpath(path))
    problems = validate(budget)
    if problems:
        raise ValueError("Invalid budget: " + "; ".join(problems))
    return budget, sources


def rule(budget, rule_id):
    """Return the rule config, or ``None`` if the rule is missing or disabled."""
    cfg = budget.get("rules", {}).get(rule_id)
    if not cfg or not cfg.get("enabled", True):
        return None
    return cfg


def path_in_scope(budget, asset_path):
    """Whether a content path is inside the budget's content roots and not excluded."""
    scope = budget.get("scope", {})
    roots = scope.get("content_roots", ["/Game"])
    if not any(asset_path == r or asset_path.startswith(r.rstrip("/") + "/") for r in roots):
        return False
    return not any(asset_path == e or asset_path.startswith(e.rstrip("/") + "/") for e in scope.get("exclude_paths", []))


def matches_any(path, patterns):
    return any(fnmatch.fnmatch(path, p) for p in patterns or [])


def _has_unreal():
    try:
        import unreal  # noqa: F401
        return True
    except ImportError:
        return False
