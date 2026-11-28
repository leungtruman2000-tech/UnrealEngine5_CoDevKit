# Python API

## `codevkit` package

Location: `Plugins/CoDevKit/Content/Python/codevkit`. Unreal puts it on `sys.path` when the plugin is enabled.

```python
import codevkit
codevkit.__version__   # "0.4.0"
```

### `codevkit.audit` (editor)

| Function | Description |
|---|---|
| `run(map_path=None, label="audit", budget_path=None, out_dir=None, write=True)` | Load `map_path` (or use the open level), collect, run all enabled rules, write reports. Returns the result dict (`summary`, `findings`, `data`, `report_paths`). See [Audit.md](Audit.md). |
| `collect.collect(budget, map_path=None)` | The data-gathering pass on its own → `AuditData` |
| `rules.RULES` | `{rule_id: fn(data, cfg) -> [finding]}` — add your own here |

### `codevkit.budget` (pure Python)

| Function | Description |
|---|---|
| `load(project=None, extra_path=None)` | Effective budget `(budget, sources)`: defaults → project → extra |
| `merge(base, override)` | Recursive merge used by `load` |
| `validate(budget)` | List of problems (empty = valid) |
| `rule(budget, rule_id)` | Rule config, or `None` if missing/disabled |

### `codevkit.report` (pure Python)

`write_all(result, out_dir, basename)`, `to_markdown(result)`, `to_html(result)`.

### `codevkit.cli`

Headless entry point: `cli.py audit [--map M] [--label L] [--budget B] [--out DIR]`. Prints `CODEVKIT_RESULT {json}`.

### `codevkit.compare` (pure Python)

| Function | Description |
|---|---|
| `load_set(bench_dir, label, include_unreliable=False, include_unverified=False)` | All runs of a label with their sidecars; unreliable/unverified excluded by default |
| `compare_bench(set_a, set_b, budget=None, min_delta_ms=0.1, min_pct=0.01)` | Per-shot verdicts for timings, GPU passes, memory, counts; budget check — see [Compare.md](Compare.md) |
| `compare_audits(before, after)` | Rule statuses and summary deltas between two audit results |
| `python -I compare.py bench\|audit ...` | CLI used by `CompareRuns.ps1` |

### `codevkit.profile` (pure Python)

| Function | Description |
|---|---|
| `analyse(csv_path)` | Slice a `codev.bench` CSV profiler capture by `CDK_BEGIN/END` events → per-shot threads, GPU passes, memory, PSO misses |
| `shot_windows(header, rows)` | Shot name → frame range from the events |
| `summary_lines(profile, top=6)` | Console summary |
| `python -I profile.py <bench>.json` | Writes `<bench>.profile.json` (run automatically by `RunBenchmark.ps1`) |

### `codevkit.bench` (editor)

| Function | Description |
|---|---|
| `find_cameras(tag="Bench")` | `[(shot_name, actor)]` for cameras tagged `<tag>:<ShotName>`, sorted by name |
| `add_camera(shot_name, location, rotation, focal_length=24.0, tag="Bench", folder="_Benchmark")` | Spawn or move a tagged CineCamera |
| `pilot(shot_name, tag="Bench")` | Pilot the level viewport through a benchmark camera (game view, 100% SP) |
| `screenshot(shot_name, path, width=1280, height=720, tag="Bench")` | Queue a high-res screenshot through a camera. One per editor tick — a new request replaces a pending one |

### `codevkit.textures` (pure Python)

| Function | Description |
|---|---|
| `parse(text)` | Parse `ListTextures` output (raw text or MCP JSON wrapper) into dicts |
| `summarise(textures, content_root="/Game/")` | Resident/max MB, 4K count, non-streaming count, resolution/format histograms, largest |
| `python -m codevkit.textures dump.txt [out.json]` | Command-line use outside the editor |

## `unreal.CoDevKitEditorLibrary` (C++, editor)

Blueprint category **CoDevKit**.

| Function | Description |
|---|---|
| `start_frame_capture(num_frames=300, warmup_frames=60)` | Start sampling editor frame stats (indicative only — use the benchmark for numbers) |
| `get_frame_capture_status()` | `"idle"`, `"warmup"`, `"running"`, `"done"` |
| `get_frame_capture_json()` | Summary JSON (same metrics as the benchmark) |
| `set_background_throttle(enabled)` | Toggle **Use Less CPU when in Background** (saved). Turn off while scripts drive an unfocused editor |
| `get_background_throttle()` | Current value |
| `is_interactive_editor()` | `True` in the editor UI, `False` in commandlets |
| `describe_material(material)` | JSON: domain, blend mode, shading models, two-sided, Nanite usage, connected inputs, expression counts (no shader compile; safe headless) |

```python
import unreal, json
unreal.CoDevKitEditorLibrary.set_background_throttle(False)
unreal.CoDevKitEditorLibrary.start_frame_capture(300, 60)
# ...a few seconds later...
stats = json.loads(unreal.CoDevKitEditorLibrary.get_frame_capture_json())
```

## Console commands

| Command | Module | Description |
|---|---|---|
| `codev.bench [...]` | CoDevKit (runtime) | Camera benchmark — see [Benchmark.md](Benchmark.md) |
