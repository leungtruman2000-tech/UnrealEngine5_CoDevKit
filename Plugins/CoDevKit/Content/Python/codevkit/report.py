"""Report writers for audit results: JSON (machines), Markdown (repos/PRs), HTML (people).

Pure Python — works in and out of the editor.
"""

import html
import json
import os

_SEV_LABEL = {"error": "Error", "warning": "Warning", "info": "Info"}
_SEV_ICON = {"error": "🔴", "warning": "🟠", "info": "🔵"}


def write_all(result, out_dir, basename):
    os.makedirs(out_dir, exist_ok=True)
    paths = {
        "json": os.path.join(out_dir, basename + ".json"),
        "md": os.path.join(out_dir, basename + ".md"),
        "html": os.path.join(out_dir, basename + ".html"),
    }
    result = dict(result, report_paths=paths)
    with open(paths["json"], "w", encoding="utf-8") as f:
        json.dump(result, f, indent=1)
    with open(paths["md"], "w", encoding="utf-8") as f:
        f.write(to_markdown(result))
    with open(paths["html"], "w", encoding="utf-8") as f:
        f.write(to_html(result))
    return paths


def _fmt(n):
    if isinstance(n, float):
        return "{:,.1f}".format(n)
    if isinstance(n, int):
        return "{:,}".format(n)
    return "" if n is None else str(n)


def _metrics(result):
    s = result["summary"]
    return [
        ("Actors", s["actors"]),
        ("Primitive components", s["primitive_components"]),
        ("StaticMeshActors", s["static_mesh_actors"]),
        ("Unique meshes", s["unique_meshes"]),
        ("Materials (incl. instances)", s["materials"]),
        ("Textures", s["textures"]),
        ("Texture memory (est., MB)", s["texture_mb_estimate"]),
    ]


# --- Markdown ------------------------------------------------------------------------------------

def to_markdown(result):
    s = result["summary"]
    out = []
    out.append("# CoDevKit Audit — %s\n" % result["map"])
    out.append("| | |\n|---|---|")
    out.append("| Project | %s |" % result["project"])
    out.append("| Label | %s |" % result["label"])
    out.append("| Date | %s |" % result["timestamp"])
    out.append("| Engine | %s |" % result["engine"])
    out.append("| Mode | %s |" % ("interactive editor" if result["interactive"] else "headless"))
    out.append("| Budget | %s |" % "<br>".join(result["budget"]["sources"]))
    out.append("| Duration | %ss |\n" % s["duration_s"])
    out.append("**%d errors · %d warnings · %d info**\n" % (s["errors"], s["warnings"], s["info"]))

    out.append("## Level metrics\n")
    out.append("| Metric | Value |\n|---|---|")
    for name, value in _metrics(result):
        out.append("| %s | %s |" % (name, _fmt(value)))
    out.append("")

    out.append("## Findings\n")
    if not result["findings"]:
        out.append("No findings — everything is within budget.\n")
    out.append("| | Rule | Finding | Auto-fix |\n|---|---|---|---|")
    for f in result["findings"]:
        out.append("| %s | `%s` | %s | %s |" % (_SEV_ICON.get(f["severity"], ""), f["rule"], f["title"],
                                             "`%s`" % f["auto_fix"] if f.get("auto_fix") else ""))
    out.append("")

    for f in result["findings"]:
        out.append("### %s %s\n" % (_SEV_ICON.get(f["severity"], ""), f["title"]))
        out.append("`%s` · %s\n" % (f["rule"], _SEV_LABEL.get(f["severity"], f["severity"])))
        if f.get("summary"):
            out.append(f["summary"] + "\n")
        if f.get("why"):
            out.append("**Why it matters:** %s\n" % f["why"])
        if f.get("fix"):
            out.append("**Fix:** %s%s\n" % (f["fix"], " *(automatic: `%s`)*" % f["auto_fix"] if f.get("auto_fix") else ""))
        if f.get("items"):
            out.append("| Item | Detail |\n|---|---|")
            for item in f["items"]:
                out.append("| %s | %s |" % (item.get("name", ""), item.get("detail", "")))
            if f.get("items_total", 0) > len(f["items"]):
                out.append("\n*… and %d more (see JSON).*" % (f["items_total"] - len(f["items"])))
            out.append("")
    if result.get("skipped_rules"):
        out.append("*Disabled rules: %s*\n" % ", ".join("`%s`" % r for r in result["skipped_rules"]))
    return "\n".join(out) + "\n"


# --- HTML ----------------------------------------------------------------------------------------

_CSS = """
:root { --bg:#f6f7f9; --card:#fff; --ink:#1d2330; --muted:#667085; --line:#e4e7ec;
        --err:#d92d20; --warn:#dc6803; --info:#1570ef; }
@media (prefers-color-scheme: dark) { :root { --bg:#0f1218; --card:#171b23; --ink:#e7eaf0; --muted:#98a2b3; --line:#2a303b; } }
* { box-sizing:border-box; } body { margin:0; font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif; background:var(--bg); color:var(--ink); }
main { max-width:1100px; margin:0 auto; padding:32px 20px 64px; }
h1 { font-size:22px; margin:0 0 4px; } h2 { font-size:16px; margin:32px 0 12px; }
.sub { color:var(--muted); margin-bottom:20px; }
.tiles { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px; }
.tile { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:12px 14px; }
.tile b { display:block; font-size:20px; } .tile span { color:var(--muted); font-size:12px; }
.tile.err b { color:var(--err); } .tile.warn b { color:var(--warn); } .tile.info b { color:var(--info); }
.f { background:var(--card); border:1px solid var(--line); border-left:4px solid var(--line); border-radius:10px; margin:10px 0; }
.f.error { border-left-color:var(--err); } .f.warning { border-left-color:var(--warn); } .f.info { border-left-color:var(--info); }
.f summary { cursor:pointer; padding:12px 14px; list-style:none; display:flex; gap:10px; align-items:baseline; }
.f summary::-webkit-details-marker { display:none; }
.sev { font-size:11px; font-weight:600; text-transform:uppercase; letter-spacing:.04em; padding:2px 6px; border-radius:4px; color:#fff; }
.sev.error { background:var(--err); } .sev.warning { background:var(--warn); } .sev.info { background:var(--info); }
.rule { color:var(--muted); font-family:ui-monospace,Consolas,monospace; font-size:12px; margin-left:auto; white-space:nowrap; }
.body { padding:0 14px 14px; } .body p { margin:6px 0; }
.auto { display:inline-block; font-family:ui-monospace,Consolas,monospace; font-size:12px; background:var(--bg); border:1px solid var(--line); border-radius:4px; padding:1px 6px; }
table { width:100%; border-collapse:collapse; margin-top:8px; font-size:13px; }
td, th { text-align:left; padding:5px 8px; border-top:1px solid var(--line); vertical-align:top; }
th { color:var(--muted); font-weight:500; } td.n { text-align:right; font-variant-numeric:tabular-nums; }
.meta td:first-child { color:var(--muted); width:110px; } footer { color:var(--muted); font-size:12px; margin-top:32px; }
"""


def _e(s):
    return html.escape("" if s is None else str(s))


def to_html(result):
    s = result["summary"]
    parts = ["<!doctype html><html lang='en'><head><meta charset='utf-8'>",
             "<meta name='viewport' content='width=device-width,initial-scale=1'>",
             "<title>CoDevKit Audit — %s</title><style>%s</style></head><body><main>" % (_e(result["map"]), _CSS)]
    parts.append("<h1>CoDevKit Audit</h1><div class='sub'>%s · %s · %s</div>" % (
        _e(result["map"]), _e(result["label"]), _e(result["timestamp"])))

    parts.append("<div class='tiles'>")
    parts.append("<div class='tile err'><b>%d</b><span>errors</span></div>" % s["errors"])
    parts.append("<div class='tile warn'><b>%d</b><span>warnings</span></div>" % s["warnings"])
    parts.append("<div class='tile info'><b>%d</b><span>info</span></div>" % s["info"])
    for name, value in _metrics(result):
        parts.append("<div class='tile'><b>%s</b><span>%s</span></div>" % (_e(_fmt(value)), _e(name)))
    parts.append("</div>")

    parts.append("<h2>Findings</h2>")
    if not result["findings"]:
        parts.append("<p>No findings — everything is within budget.</p>")
    for f in result["findings"]:
        sev = f["severity"]
        parts.append("<details class='f %s'%s><summary><span class='sev %s'>%s</span><strong>%s</strong><span class='rule'>%s</span></summary><div class='body'>"
                     % (sev, " open" if sev == "error" else "", sev, _e(_SEV_LABEL.get(sev, sev)), _e(f["title"]), _e(f["rule"])))
        if f.get("summary"):
            parts.append("<p>%s</p>" % _e(f["summary"]))
        if f.get("why"):
            parts.append("<p><b>Why it matters:</b> %s</p>" % _e(f["why"]))
        if f.get("fix"):
            auto = " <span class='auto'>auto-fix: %s</span>" % _e(f["auto_fix"]) if f.get("auto_fix") else ""
            parts.append("<p><b>Fix:</b> %s%s</p>" % (_e(f["fix"]), auto))
        if f.get("items"):
            parts.append("<table><tr><th>Item</th><th>Detail</th></tr>")
            for item in f["items"]:
                parts.append("<tr><td>%s</td><td>%s</td></tr>" % (_e(item.get("name")), _e(item.get("detail"))))
            parts.append("</table>")
            if f.get("items_total", 0) > len(f["items"]):
                parts.append("<p class='sub'>… and %d more in the JSON report.</p>" % (f["items_total"] - len(f["items"])))
        parts.append("</div></details>")

    parts.append("<h2>Run</h2><table class='meta'>")
    for k, v in (("Project", result["project"]), ("Engine", result["engine"]),
                 ("Mode", "interactive editor" if result["interactive"] else "headless"),
                 ("Budget", " + ".join(result["budget"]["sources"])), ("Duration", "%ss" % s["duration_s"])):
        parts.append("<tr><td>%s</td><td>%s</td></tr>" % (_e(k), _e(v)))
    parts.append("</table><footer>Generated by CoDevKit Audit.</footer></main></body></html>")
    return "".join(parts)
