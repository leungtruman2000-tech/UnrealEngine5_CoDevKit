"""Parse and summarise Unreal ``ListTextures`` console output.

Pure Python (no ``unreal`` import), so it also runs outside the editor::

    python -m codevkit.textures dump.txt [out.json]

``dump.txt`` may be raw console text or an MCP JSON wrapper ``{"returnValue": "..."}``.
"""

import collections
import json
import re
import sys

_ROW = re.compile(
    r"^(\d+)x(\d+) \((\d+) KB, (-?\d+)\), (\d+)x(\d+) \((\d+) KB\), (\w+), (\w+), ([^,]+), (\w+), (\w+), (\w+), (\d+), (\d+), (\w+)"
)


def parse(text):
    """Return a list of texture dicts parsed from ``ListTextures`` output."""
    try:
        text = json.loads(text)["returnValue"]
    except (ValueError, KeyError, TypeError):
        pass
    textures = []
    for line in text.splitlines():
        m = _ROW.match(line.strip())
        if not m:
            continue
        g = m.groups()
        textures.append({
            "max_w": int(g[0]), "max_h": int(g[1]), "max_kb": int(g[2]), "authored_bias": int(g[3]),
            "cur_w": int(g[4]), "cur_h": int(g[5]), "cur_kb": int(g[6]),
            "format": g[7], "group": g[8], "name": g[9].strip(),
            "streaming": g[10] == "YES", "vt": g[12] == "YES", "usage": int(g[13]), "mips": int(g[14]),
        })
    return textures


def summarise(textures, content_root="/Game/"):
    """Summarise parsed textures under ``content_root`` (memory, 4K count, non-streaming, histograms)."""
    project = [t for t in textures if t["name"].startswith(content_root)]
    res = collections.Counter("%dx%d" % (t["max_w"], t["max_h"]) for t in project)
    fmt = collections.Counter(t["format"] for t in project)
    largest = sorted(project, key=lambda t: -t["max_kb"])[:10]
    return {
        "textures_loaded": len(textures),
        "project_textures": len(project),
        "project_inmem_mb": round(sum(t["cur_kb"] for t in project) / 1024, 1),
        "project_max_mb": round(sum(t["max_kb"] for t in project) / 1024, 1),
        "project_4k_count": sum(1 for t in project if max(t["max_w"], t["max_h"]) >= 4096),
        "project_non_streaming": sum(1 for t in project if not t["streaming"]),
        "resolution_histogram": dict(res.most_common()),
        "format_histogram": dict(fmt.most_common()),
        "largest": [
            {"name": t["name"].split(".")[-1], "max": "%dx%d" % (t["max_w"], t["max_h"]),
             "mb": round(t["max_kb"] / 1024, 1), "format": t["format"]}
            for t in largest
        ],
    }


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    textures = parse(open(argv[1], encoding="utf-8").read())
    summary = summarise(textures)
    print(json.dumps(summary, indent=1))
    if len(argv) > 2:
        with open(argv[2], "w", encoding="utf-8") as f:
            json.dump({"summary": summary, "textures": textures}, f, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
