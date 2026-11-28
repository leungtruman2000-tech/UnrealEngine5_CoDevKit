"""Per-shot analysis of CSV profiler captures written by ``codev.bench``.

Pure Python (standard library only) so it runs anywhere — ``Scripts/RunBenchmark.ps1`` calls it with the
engine's bundled Python after each run::

    python -I profile.py <bench>.json            # writes <bench>.profile.json and prints a summary

The CSV profiler records ~350 stats per frame. ``codev.bench`` marks each shot's sampling window with
the events ``CDK_BEGIN:<Shot>`` / ``CDK_END:<Shot>``; this module slices those frames and reports, per shot:

* ``threads``   frame / game / render / RHI / GPU ms (median, p95) from the CSV's own timers
* ``gpu_passes`` median and p95 ms of every ``GPU/<Pass>`` stat (needs ``-csvGpuStats``), sorted by cost,
                 plus each pass's share of the GPU frame
* ``memory``    GPU local memory used/budget, process physical memory, texture/mesh streaming pools,
                 shader memory, Nanite streaming, render-target pool peak (medians, MB)
* ``hitches``   PSO (shader pipeline) compile misses during sampling — the classic first-run hitch source
"""

import csv
import json
import os
import statistics
import sys

THREAD_COLUMNS = {
    "frame_ms": "FrameTime",
    "game_ms": "GameThreadTime",
    "render_ms": "RenderThreadTime",
    "rhi_ms": "RHIThreadTime",
    "gpu_ms": "GPUTime",
}

MEMORY_COLUMNS = {
    "gpu_local_used_mb": "GPUMem/LocalUsedMB",
    "gpu_local_budget_mb": "GPUMem/LocalBudgetMB",
    "gpu_system_used_mb": "GPUMem/SystemUsedMB",
    "process_physical_mb": "PhysicalUsedMB",
    # StreamingPool = RequiredPool: texture memory the current view needs at its wanted mips.
    # CachedMips = mips still resident but no longer needed (left over from earlier views).
    "texture_required_mb": "TextureStreaming/StreamingPool",
    "texture_cached_unneeded_mb": "TextureStreaming/CachedMips",
    "texture_non_streaming_mips_mb": "TextureStreaming/NonStreamingMips",
    "mesh_resident_mb": "TextureStreaming/ResidentMeshMem",
    "mesh_streamed_mb": "TextureStreaming/StreamedMeshMem",
    "shader_memory_mb": "Shaders/ShaderMemoryMB",
    "nanite_root_data_mb": "NaniteStreaming/RootDataSizeMB",
    "render_target_pool_peak_mb": "RenderTargetPool/PeakUsedMB",
    "transient_memory_mb": "TransientMemoryUsedMB",
}

PSO_COLUMNS = ("PSO/PSOMisses", "PSO/PSOMissesOnHitch", "PSO/PSOComputeMisses", "PSO/PSOComputeMissesOnHitch")


def read_csv(path):
    """Return (header, rows) — rows are lists of strings, the trailing header/metadata rows removed."""
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f)
        header = next(reader)
        rows = []
        for row in reader:
            if not row:
                continue
            if row[0] == header[0] or row[0].startswith("["):   # repeated header / metadata at the end
                break
            rows.append(row)
    return header, rows


def _events(cell):
    # "CDK_BEGIN:01_Hero##3.57;Cmd: viewmode lit##4.2" -> ["CDK_BEGIN:01_Hero", "Cmd: viewmode lit"]
    return [e.split("##", 1)[0].strip() for e in cell.split(";") if e.strip()] if cell else []


def shot_windows(header, rows):
    """Map shot name -> (first_row, last_row_exclusive) from CDK_BEGIN/CDK_END events."""
    events_col = header.index("EVENTS") if "EVENTS" in header else 0
    begins, windows = {}, {}
    for i, row in enumerate(rows):
        for ev in _events(row[events_col] if events_col < len(row) else ""):
            if ev.startswith("CDK_BEGIN:"):
                begins[ev[len("CDK_BEGIN:"):]] = i
            elif ev.startswith("CDK_END:"):
                name = ev[len("CDK_END:"):]
                if name in begins:
                    windows[name] = (begins.pop(name), i)
    return windows


def _column(header, rows, name, start, end):
    if name not in header:
        return None
    idx = header.index(name)
    out = []
    for row in rows[start:end]:
        try:
            out.append(float(row[idx]))
        except (ValueError, IndexError):
            pass
    return out or None


def _pct(values, p):
    s = sorted(values)
    return s[min(len(s) - 1, max(0, int(p * (len(s) - 1))))]


def _stat(values):
    return {"median": round(statistics.median(values), 3), "p95": round(_pct(values, 0.95), 3)}


def analyse(csv_path):
    header, rows = read_csv(csv_path)
    windows = shot_windows(header, rows)
    gpu_cols = [c for c in header if c.startswith("GPU/")]
    shots = {}
    for name, (start, end) in sorted(windows.items()):
        shot = {"frames": end - start, "threads": {}, "gpu_passes": [], "memory": {}, "hitches": {}}
        for key, col in THREAD_COLUMNS.items():
            vals = _column(header, rows, col, start, end)
            if vals:
                shot["threads"][key] = _stat(vals)

        gpu_total = shot["threads"].get("gpu_ms", {}).get("median")
        passes = []
        for col in gpu_cols:
            vals = _column(header, rows, col, start, end)
            if not vals:
                continue
            st = _stat(vals)
            if st["median"] <= 0 and st["p95"] <= 0:
                continue
            st["pass"] = col[len("GPU/"):]
            st["share"] = round(st["median"] / gpu_total, 3) if gpu_total else None
            passes.append(st)
        shot["gpu_passes"] = sorted(passes, key=lambda p: -p["median"])

        for key, col in MEMORY_COLUMNS.items():
            vals = _column(header, rows, col, start, end)
            if vals:
                shot["memory"][key] = round(statistics.median(vals), 1)

        for col in PSO_COLUMNS:
            vals = _column(header, rows, col, start, end)
            if vals:
                shot["hitches"][col.split("/", 1)[1]] = int(sum(vals))
        shots[name] = shot

    return {
        "schema": 1,
        "csv": os.path.abspath(csv_path),
        "frames_total": len(rows),
        "stat_columns": len(header),
        "gpu_stats_present": bool(gpu_cols),
        "shots": shots,
    }


def summary_lines(profile, top=6):
    lines = []
    for name, shot in profile["shots"].items():
        gpu = shot["threads"].get("gpu_ms", {}).get("median")
        passes = ", ".join("%s %.2f" % (p["pass"], p["median"]) for p in shot["gpu_passes"][:top])
        mem = shot["memory"]
        lines.append("%-20s GPU %5.2f ms | top passes: %s" % (name, gpu or 0, passes))
        lines.append("%-20s VRAM %s/%s MB | textures needed %s MB | RT pool peak %s MB | PSO misses %s" % (
            "", mem.get("gpu_local_used_mb", "?"), mem.get("gpu_local_budget_mb", "?"),
            mem.get("texture_required_mb", "?"), mem.get("render_target_pool_peak_mb", "?"),
            shot["hitches"].get("PSOMisses", "?")))
    return lines


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    bench_path = argv[1]
    with open(bench_path, encoding="utf-8") as f:
        bench = json.load(f)
    csv_path = bench.get("csv") or os.path.splitext(bench_path)[0] + ".csv"
    if not os.path.isfile(csv_path):
        print("No CSV capture for %s" % bench_path)
        return 2
    profile = analyse(csv_path)
    out = os.path.splitext(bench_path)[0] + ".profile.json"
    with open(out, "w", encoding="utf-8") as f:
        json.dump(profile, f, indent=1)
    for line in summary_lines(profile):
        print(line)
    print("Profile: %s" % out)
    return 0


if __name__ == "__main__" or not __package__:
    sys.exit(main(sys.argv))
