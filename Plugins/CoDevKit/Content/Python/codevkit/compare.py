"""Compare benchmark run sets and audits — before/after you can trust.

Pure Python (stdlib only); ``Scripts/CompareRuns.ps1`` runs it with the engine's bundled Python.

Benchmark sets
--------------
A *set* is every run with the same label (``RunBenchmark.ps1 -Label X -Repeat 3``). For each shot and metric the
set's value is the **median of the run medians**; its **range** is min..max across runs. A change from set A to
set B is called **significant** only when the two ranges don't overlap *and* the difference exceeds a floor
(``min_delta_ms`` for timings, ``min_delta_pct`` relative). With fewer than 2 runs on either side the verdict is
"insufficient data". Unreliable runs (preflight/telemetry problems) are excluded unless asked for; runs from
before reliability sidecars existed are "unverified" and excluded unless asked for.

Audits
------
Two audit JSONs → per-rule status (resolved / new / improved / regressed / unchanged) and summary deltas.

CLI::

    python -I compare.py bench --dir <Saved/CoDevKit/Bench> --before baseline --after instanced [--project <dir>]
    python -I compare.py audit --before <a.json> --after <b.json>
"""

import argparse
import datetime
import json
import os
import re
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from codevkit import budget as budget_mod  # noqa: E402
from codevkit import report as report_mod  # noqa: E402

TIMING_METRICS = [  # (key, label, source)  source: "bench" median from bench JSON, "bench_p99", "profile_thread"
    ("frame_ms", "Frame", "bench"),
    ("game_ms", "Game thread", "bench"),
    ("render_ms", "Render thread", "bench"),
    ("gpu_ms", "GPU", "bench"),
    ("frame_ms_p99", "Frame p99", "bench_p99"),
]
MEMORY_METRICS = [
    ("gpu_local_used_mb", "VRAM used (MB)"),
    ("texture_required_mb", "Textures needed (MB)"),
    ("render_target_pool_peak_mb", "Render-target pool peak (MB)"),
]
COUNT_METRICS = [("draw_calls", "Draw calls"), ("primitives", "Primitives")]


# --- Loading -------------------------------------------------------------------------------------

def _read(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def load_set(bench_dir, label, include_unreliable=False, include_unverified=False):
    """Load every run of a label. Returns {"label", "runs": [...], "excluded": [...]}."""
    pattern = re.compile(r"^%s_(\d{8}_\d{6})\.json$" % re.escape(label))
    runs, excluded = [], []
    for name in sorted(os.listdir(bench_dir)):
        m = pattern.match(name)
        if not m:
            continue
        path = os.path.join(bench_dir, name)
        base = path[:-len(".json")]
        run = {"file": name, "stamp": m.group(1), "bench": _read(path),
               "preflight": _read(base + ".preflight.json") if os.path.isfile(base + ".preflight.json") else None,
               "profile": _read(base + ".profile.json") if os.path.isfile(base + ".profile.json") else None}
        if run["preflight"] is None:
            run["status"] = "unverified"
        else:
            run["status"] = "reliable" if run["preflight"].get("reliable", False) else "unreliable"
        keep = (run["status"] == "reliable" or (run["status"] == "unreliable" and include_unreliable)
                or (run["status"] == "unverified" and include_unverified))
        (runs if keep else excluded).append(run)
    return {"label": label, "runs": runs, "excluded": [{"file": r["file"], "status": r["status"]} for r in excluded]}


def _env_key(run):
    e = run["bench"].get("environment", run["bench"])  # schema 1 had fields at the top level
    tier = (run["preflight"] or {}).get("tier")
    return {"gpu": e.get("gpu"), "resolution": e.get("resolution"), "engine": e.get("engine"),
            "map": e.get("map"), "tier": tier}


def _shot_value(run, shot, key, source):
    s = run["bench"].get("shots", {}).get(shot)
    if not s:
        return None
    if source == "bench":
        return (s.get(key) or {}).get("median")
    if source == "bench_p99":
        return (s.get(key.replace("_p99", "")) or {}).get("p99")
    return None


def _profile_pass(run, shot, pass_name):
    p = (run["profile"] or {}).get("shots", {}).get(shot)
    if not p:
        return None
    for gp in p.get("gpu_passes", []):
        if gp["pass"] == pass_name:
            return gp["median"]
    return 0.0  # pass absent in this run = not executed


def _profile_memory(run, shot, key):
    p = (run["profile"] or {}).get("shots", {}).get(shot)
    return (p or {}).get("memory", {}).get(key)


# --- Statistics ----------------------------------------------------------------------------------
#
# Values arrive as lists of (stamp, value) in run order. Two analyses:
#
# * Paired (runs interleaved A,B,A,B…, RunBenchmark -AltLabel): each B run is compared with the A run
#   recorded right before it. Machine drift hits both sides of a pair equally and cancels. Significant when
#   every paired difference has the same sign and the median difference clears the floor.
# * Unpaired (sets recorded one after another): significant when the run ranges don't overlap and the
#   difference clears the floor — *unless* a set drifts (its runs trend monotonically by more than the
#   floor), in which case the verdict is "drift": the change can't be separated from the machine settling.

def _values(pairs):
    return [v for _, v in pairs if v is not None]


def _drift_span(pairs, min_delta, min_pct):
    """Size of a steady trend across a set's runs (0 if the runs don't trend monotonically past the floor)."""
    vals = _values(pairs)
    if len(vals) < 3:
        return 0.0
    steps = [b - a for a, b in zip(vals, vals[1:])]
    monotonic = all(s > 0 for s in steps) or all(s < 0 for s in steps)
    span = abs(vals[-1] - vals[0])
    if monotonic and span >= min_delta and span >= min_pct * max(abs(statistics.median(vals)), 1e-9):
        return span
    return 0.0


def interleaved(set_a, set_b):
    """True when the two sets were recorded alternately (A,B,A,B… or B,A,B,A…) with equal counts."""
    sa, sb = [r["stamp"] for r in set_a["runs"]], [r["stamp"] for r in set_b["runs"]]
    if len(sa) != len(sb) or len(sa) < 2:
        return False
    order = sorted([(s, "a") for s in sa] + [(s, "b") for s in sb])
    return all(order[i][1] != order[i + 1][1] for i in range(len(order) - 1))


def _verdict(pa, pb, paired=False, lower_is_better=True, min_delta=0.1, min_pct=0.01):
    a, b = _values(pa), _values(pb)
    if not a or not b:
        return None
    va, vb = statistics.median(a), statistics.median(b)
    delta = vb - va
    pct = delta / va if va else None
    out = {"before": round(va, 3), "after": round(vb, 3), "delta": round(delta, 3),
           "pct": round(pct, 4) if pct is not None else None,
           "before_range": [round(min(a), 3), round(max(a), 3)], "after_range": [round(min(b), 3), round(max(b), 3)],
           "n": [len(a), len(b)], "method": "paired" if paired else "unpaired"}
    if len(a) < 2 or len(b) < 2:
        out["verdict"] = "insufficient"
        return out

    def big(d, base):
        return abs(d) >= min_delta and (not base or abs(d / base) >= min_pct)

    if paired:
        # Pair each B with the A recorded closest before it (or after, if B came first).
        merged = sorted([(s, "a", v) for s, v in pa if v is not None] + [(s, "b", v) for s, v in pb if v is not None])
        diffs = [merged[i + 1][2] - merged[i][2] if merged[i][1] == "a" else merged[i][2] - merged[i + 1][2]
                 for i in range(0, len(merged) - 1, 2)]
        out["paired_deltas"] = [round(d, 3) for d in diffs]
        # Every pair must move the same way *and* clear the floor on its own. A median-based rule let one
        # disturbed pair (a background hiccup slowing a whole run) plus two tiny same-sign pairs pass — with
        # 3 pairs, same-sign-by-chance alone happens 25% of the time per metric.
        same_sign = all(d > 0 for d in diffs) or all(d < 0 for d in diffs)
        if same_sign and all(big(d, va) for d in diffs):
            out["verdict"] = "better" if (diffs[0] < 0) == lower_is_better else "worse"
        else:
            out["verdict"] = "same"
        return out

    separated = max(b) < min(a) or min(b) > max(a)
    if separated and big(delta, va):
        # A drift only invalidates the verdict when it's comparable to the change itself.
        drift = max(_drift_span(pa, min_delta, min_pct), _drift_span(pb, min_delta, min_pct))
        out["drift_span"] = round(drift, 3)
        if drift * 2 >= abs(delta):
            out["verdict"] = "drift"
        else:
            out["verdict"] = "better" if (delta < 0) == lower_is_better else "worse"
    else:
        out["verdict"] = "same"
    return out


# --- Benchmark comparison ------------------------------------------------------------------------

def compare_bench(set_a, set_b, budget=None, min_delta_ms=0.1, min_pct=0.01, top_passes=8):
    warnings = []
    for s in (set_a, set_b):
        if len(s["runs"]) < 3:
            warnings.append("Set '%s' has %d usable run(s); use at least 3 for trustworthy verdicts." % (s["label"], len(s["runs"])))
        if s["excluded"]:
            warnings.append("Set '%s': excluded %s." % (s["label"], ", ".join("%s (%s)" % (e["file"], e["status"]) for e in s["excluded"])))

    envs = {}
    for s in (set_a, set_b):
        for r in s["runs"]:
            for k, v in _env_key(r).items():
                envs.setdefault(k, set()).add(v)
    for k, vals in envs.items():
        if len(vals) > 1 and k != "tier":
            warnings.append("Runs differ in %s: %s — results may not be comparable." % (k, ", ".join(sorted(map(str, vals)))))
    tiers_a = {_env_key(r)["tier"] for r in set_a["runs"]}
    tiers_b = {_env_key(r)["tier"] for r in set_b["runs"]}

    paired = interleaved(set_a, set_b)
    if not paired and len(set_a["runs"]) >= 2 and len(set_b["runs"]) >= 2:
        warnings.append("Sets were recorded one after another, not interleaved: machine drift between them can't be "
                        "cancelled. Metrics where a set trends steadily are marked 'drift'. For trustworthy CPU-side "
                        "numbers record with RunBenchmark -AltLabel (A,B,A,B…).")

    def series(runs, fn):
        return [(r["stamp"], fn(r)) for r in sorted(runs, key=lambda r: r["stamp"])]

    shots = sorted({sh for s in (set_a, set_b) for r in s["runs"] for sh in r["bench"].get("shots", {})})
    result_shots = {}
    for shot in shots:
        entry = {"timings": {}, "gpu_passes": {}, "memory": {}, "counts": {}}
        for key, label, source in TIMING_METRICS:
            floor_ms, floor_pct = (max(0.5, min_delta_ms), max(0.05, min_pct)) if source == "bench_p99" else (min_delta_ms, min_pct)
            v = _verdict(series(set_a["runs"], lambda r: _shot_value(r, shot, key, source)),
                         series(set_b["runs"], lambda r: _shot_value(r, shot, key, source)),
                         paired, True, floor_ms, floor_pct)
            if v:
                v["label"] = label
                entry["timings"][key] = v
        for key, label in COUNT_METRICS:
            v = _verdict(series(set_a["runs"], lambda r: _shot_value(r, shot, key, "bench")),
                         series(set_b["runs"], lambda r: _shot_value(r, shot, key, "bench")),
                         paired, True, 1, min_pct)
            if v:
                v["label"] = label
                entry["counts"][key] = v
        # GPU passes: the most expensive ones on either side
        pass_names = set()
        for r in set_a["runs"] + set_b["runs"]:
            p = (r["profile"] or {}).get("shots", {}).get(shot, {})
            pass_names.update(gp["pass"] for gp in p.get("gpu_passes", [])[:top_passes])
        for name in pass_names:
            v = _verdict(series([r for r in set_a["runs"] if r["profile"]], lambda r: _profile_pass(r, shot, name)),
                         series([r for r in set_b["runs"] if r["profile"]], lambda r: _profile_pass(r, shot, name)),
                         paired, True, max(0.1, min_delta_ms), 0.05)
            if v:
                entry["gpu_passes"][name] = v
        entry["gpu_passes"] = dict(sorted(entry["gpu_passes"].items(), key=lambda kv: -max(kv[1]["before"], kv[1]["after"])))
        for key, label in MEMORY_METRICS:
            v = _verdict(series([r for r in set_a["runs"] if r["profile"]], lambda r: _profile_memory(r, shot, key)),
                         series([r for r in set_b["runs"] if r["profile"]], lambda r: _profile_memory(r, shot, key)),
                         paired, True, 16, 0.02)
            if v:
                v["label"] = label
                entry["memory"][key] = v
        result_shots[shot] = entry

    # Budget check for the "after" set, per tier.
    budget_check = None
    tier = next(iter(tiers_b)) if len(tiers_b) == 1 else None
    if budget and tier and tier in budget.get("frame_targets", {}):
        target = budget["frame_targets"][tier]
        budget_check = {"tier": tier, "targets": target, "shots": {}}
        for shot, entry in result_shots.items():
            row = {}
            for key in ("render_ms", "game_ms", "gpu_ms"):
                if key in target and key in entry["timings"]:
                    after = entry["timings"][key]["after"]
                    row[key] = {"value": after, "target": target[key], "pass": after <= target[key]}
            budget_check["shots"][shot] = row

    summary = {"better": 0, "worse": 0, "same": 0, "drift": 0, "insufficient": 0}
    for entry in result_shots.values():
        for v in entry["timings"].values():
            summary[v["verdict"]] += 1

    return {
        "schema": 1, "kind": "bench",
        "before": {"label": set_a["label"], "runs": [r["file"] for r in set_a["runs"]], "tiers": sorted(map(str, tiers_a))},
        "after": {"label": set_b["label"], "runs": [r["file"] for r in set_b["runs"]], "tiers": sorted(map(str, tiers_b))},
        "method": "paired" if paired else "unpaired",
        "rule": ("paired (interleaved runs): every B-A pair moves the same way and each pair delta >= %.2f ms and >= %.0f%%"
                 if paired else
                 "unpaired: run ranges don't overlap, |delta| >= %.2f ms and >= %.0f%%, and neither set drifts")
                % (min_delta_ms, min_pct * 100) + " (p99: >= 0.5 ms / 5%; GPU passes: >= 0.1 ms / 5%; memory: >= 16 MB / 2%)",
        "warnings": warnings, "summary": summary, "shots": result_shots, "budget": budget_check,
    }


# --- Audit comparison ----------------------------------------------------------------------------

def compare_audits(before, after):
    def by_rule(findings):
        return {f["rule"]: f for f in findings}
    fa, fb = by_rule(before["findings"]), by_rule(after["findings"])
    rules = []
    for rule in sorted(set(fa) | set(fb)):
        a, b = fa.get(rule), fb.get(rule)
        va = (a or {}).get("value") if (a or {}).get("value") is not None else (a or {}).get("count")
        vb = (b or {}).get("value") if (b or {}).get("value") is not None else (b or {}).get("count")
        if a and not b:
            status = "resolved"
        elif b and not a:
            status = "new"
        elif va is not None and vb is not None and vb < va:
            status = "improved"
        elif va is not None and vb is not None and vb > va:
            status = "regressed"
        else:
            status = "unchanged"
        rules.append({"rule": rule, "status": status, "severity": (b or a)["severity"],
                      "before": (a or {}).get("title"), "after": (b or {}).get("title"), "value_before": va, "value_after": vb})
    keys = ("errors", "warnings", "info", "actors", "primitive_components", "static_mesh_actors", "unique_meshes",
            "materials", "textures", "texture_mb_estimate")
    deltas = {k: {"before": before["summary"].get(k), "after": after["summary"].get(k)} for k in keys}
    return {"schema": 1, "kind": "audit",
            "before": {"label": before.get("label"), "timestamp": before.get("timestamp"), "map": before.get("map")},
            "after": {"label": after.get("label"), "timestamp": after.get("timestamp"), "map": after.get("map")},
            "rules": rules, "summary": deltas}


# --- Reports -------------------------------------------------------------------------------------

_ICON = {"better": "✅", "worse": "❌", "same": "≈", "drift": "〰️", "insufficient": "?"}


def _fmt_v(v, unit="ms"):
    pct = " (%+.1f%%)" % (v["pct"] * 100) if v.get("pct") is not None else ""
    return "%.2f → %.2f %s%s" % (v["before"], v["after"], unit, pct)


def bench_markdown(c):
    out = ["# CoDevKit Compare — `%s` → `%s`\n" % (c["before"]["label"], c["after"]["label"]),
           "Before: %d run(s) %s · After: %d run(s) %s\n" % (len(c["before"]["runs"]), c["before"]["tiers"],
                                                             len(c["after"]["runs"]), c["after"]["tiers"]),
           "Rule: %s.\n" % c["rule"],
           "**%(better)d better · %(worse)d worse · %(same)d no significant change · %(drift)d drift · %(insufficient)d insufficient data** (thread timings × shots)\n" % c["summary"],
           "Legend: ✅ better · ❌ worse · ≈ no significant change · 〰️ a set drifted (machine settling) — not attributable · ? too few runs\n"]
    for w in c["warnings"]:
        out.append("> ⚠️ %s" % w)
    out.append("")
    out.append("## Thread timings (median of run medians)\n")
    out.append("| Shot | Frame | Game | Render | GPU | Frame p99 |\n|---|---|---|---|---|---|")
    for shot, e in c["shots"].items():
        cells = []
        for key in ("frame_ms", "game_ms", "render_ms", "gpu_ms", "frame_ms_p99"):
            v = e["timings"].get(key)
            cells.append("%s %s" % (_ICON[v["verdict"]], _fmt_v(v, "")) if v else "")
        out.append("| %s | %s |" % (shot, " | ".join(cells)))
    if c.get("budget"):
        b = c["budget"]
        out.append("\n## Budget — tier %s (after)\n" % b["tier"])
        out.append("Targets: render %s ms, game %s ms, GPU %s ms\n" % (b["targets"].get("render_ms"), b["targets"].get("game_ms"), b["targets"].get("gpu_ms")))
        out.append("| Shot | Render | Game | GPU |\n|---|---|---|---|")
        for shot, row in b["shots"].items():
            cells = ["%s %.2f" % ("✅" if row[k]["pass"] else "❌", row[k]["value"]) if k in row else "" for k in ("render_ms", "game_ms", "gpu_ms")]
            out.append("| %s | %s |" % (shot, " | ".join(cells)))
    out.append("\n## GPU passes and memory per shot\n")
    for shot, e in c["shots"].items():
        out.append("### %s\n" % shot)
        if e["gpu_passes"]:
            out.append("| GPU pass | Before → after (ms) | |\n|---|---|---|")
            for name, v in list(e["gpu_passes"].items())[:10]:
                out.append("| %s | %s | %s |" % (name, _fmt_v(v, ""), _ICON[v["verdict"]]))
        if e["memory"] or e["counts"]:
            out.append("\n| Metric | Before → after | |\n|---|---|---|")
            for v in list(e["memory"].values()) + list(e["counts"].values()):
                out.append("| %s | %s | %s |" % (v["label"], _fmt_v(v, ""), _ICON[v["verdict"]]))
        out.append("")
    return "\n".join(out) + "\n"


def audit_markdown(c):
    icon = {"resolved": "✅", "improved": "⬆️", "regressed": "❌", "new": "🆕", "unchanged": "·"}
    out = ["# CoDevKit Audit Compare — `%s` → `%s`\n" % (c["before"]["label"], c["after"]["label"]),
           "| Metric | Before | After |\n|---|---|---|"]
    for k, v in c["summary"].items():
        out.append("| %s | %s | %s |" % (k, v["before"], v["after"]))
    out.append("\n| | Rule | Before | After |\n|---|---|---|---|")
    for r in c["rules"]:
        out.append("| %s %s | `%s` | %s | %s |" % (icon[r["status"]], r["status"], r["rule"], r["before"] or "—", r["after"] or "—"))
    return "\n".join(out) + "\n"


def to_html(markdown_text, title):
    """Minimal Markdown → HTML for the compare reports (tables, headings, quotes, bold)."""
    e = report_mod._e
    html_lines, in_table = [], False
    for line in markdown_text.splitlines():
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(set(c) <= set("-: ") for c in cells):
                continue
            if not in_table:
                html_lines.append("<table>")
                in_table = True
                html_lines.append("<tr>%s</tr>" % "".join("<th>%s</th>" % _inline(e(c)) for c in cells))
                continue
            html_lines.append("<tr>%s</tr>" % "".join("<td>%s</td>" % _inline(e(c)) for c in cells))
            continue
        if in_table:
            html_lines.append("</table>")
            in_table = False
        if line.startswith("# "):
            html_lines.append("<h1>%s</h1>" % _inline(e(line[2:])))
        elif line.startswith("## "):
            html_lines.append("<h2>%s</h2>" % _inline(e(line[3:])))
        elif line.startswith("### "):
            html_lines.append("<h2 style='font-size:14px'>%s</h2>" % _inline(e(line[4:])))
        elif line.startswith("> "):
            html_lines.append("<p class='sub'>%s</p>" % _inline(e(line[2:])))
        elif line.strip():
            html_lines.append("<p>%s</p>" % _inline(e(line)))
    if in_table:
        html_lines.append("</table>")
    return ("<!doctype html><html lang='en'><head><meta charset='utf-8'><title>%s</title><style>%s</style></head>"
            "<body><main>%s<footer>Generated by CoDevKit Compare.</footer></main></body></html>"
            % (e(title), report_mod._CSS, "".join(html_lines)))


def _inline(s):
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return re.sub(r"`(.+?)`", r"<code>\1</code>", s)


def write(result, markdown_text, out_dir, basename):
    os.makedirs(out_dir, exist_ok=True)
    paths = {k: os.path.join(out_dir, basename + ext) for k, ext in (("json", ".json"), ("md", ".md"), ("html", ".html"))}
    with open(paths["json"], "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    with open(paths["md"], "w", encoding="utf-8") as f:
        f.write(markdown_text)
    with open(paths["html"], "w", encoding="utf-8") as f:
        f.write(to_html(markdown_text, basename))
    return paths


# --- CLI -----------------------------------------------------------------------------------------

def main(argv):
    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to a legacy code page
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(prog="codevkit.compare")
    sub = ap.add_subparsers(dest="kind")
    b = sub.add_parser("bench")
    b.add_argument("--dir", required=True, help="Benchmark folder (Saved/CoDevKit/Bench)")
    b.add_argument("--before", required=True)
    b.add_argument("--after", required=True)
    b.add_argument("--project", help="Project folder (for the project budget)")
    b.add_argument("--out")
    b.add_argument("--min-delta-ms", type=float, default=0.1)
    b.add_argument("--min-pct", type=float, default=0.01)
    b.add_argument("--include-unreliable", action="store_true")
    b.add_argument("--include-unverified", action="store_true")
    a = sub.add_parser("audit")
    a.add_argument("--before", required=True)
    a.add_argument("--after", required=True)
    a.add_argument("--out")
    args = ap.parse_args(argv)

    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    if args.kind == "bench":
        set_a = load_set(args.dir, args.before, args.include_unreliable, args.include_unverified)
        set_b = load_set(args.dir, args.after, args.include_unreliable, args.include_unverified)
        budget = None
        if args.project:
            try:
                budget, _ = budget_mod.load(project=args.project)
            except Exception as e:  # budget is optional for comparisons
                print("warning: budget not loaded: %s" % e)
        result = compare_bench(set_a, set_b, budget, args.min_delta_ms, args.min_pct)
        md = bench_markdown(result)
        out = args.out or os.path.join(os.path.dirname(os.path.normpath(args.dir)), "Compare")
        paths = write(result, md, out, "bench_%s_vs_%s_%s" % (args.before, args.after, stamp))
    elif args.kind == "audit":
        result = compare_audits(_read(args.before), _read(args.after))
        md = audit_markdown(result)
        out = args.out or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(args.before))), "Compare")
        paths = write(result, md, out, "audit_%s-%s_vs_%s-%s" % (result["before"]["label"], result["before"]["timestamp"],
                                                                  result["after"]["label"], result["after"]["timestamp"]))
    else:
        ap.print_help()
        return 2
    print(md)
    print("CODEVKIT_RESULT " + json.dumps({"command": "compare", "kind": args.kind, **paths,
                                          **({"summary": result["summary"]} if args.kind == "bench" else {})}))
    return 0


if __name__ == "__main__" or not __package__:
    sys.exit(main(sys.argv[1:]))
