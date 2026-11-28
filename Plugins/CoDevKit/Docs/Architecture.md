# Architecture

## Layout

```
Plugins/
├─ CoDevKit/                         core plugin (portable, no experimental deps)
│  ├─ CoDevKit.uplugin
│  ├─ Source/
│  │  ├─ CoDevKit/                   Runtime module — must work in -game
│  │  │  ├─ Public/CoDevKitFrameStats.h      frame sample + JSON summary (shared)
│  │  │  └─ Private/CoDevKitBenchmark.cpp    `codev.bench` console command
│  │  └─ CoDevKitEditor/             Editor module
│  │     └─ Public/CoDevKitEditorLibrary.h   Blueprint/Python library
│  ├─ Content/Python/codevkit/       Python package (auto on sys.path)
│  │  ├─ audit/collect.py            one pass over level + used assets → AuditData
│  │  ├─ audit/rules.py              pure rule functions → findings (registry RULES)
│  │  ├─ budget.py, report.py        budget load/merge; JSON/MD/HTML writers
│  │  ├─ bench.py, textures.py       benchmark-camera helpers; ListTextures parser
│  │  └─ cli.py                      headless entry point (commandlet)
│  ├─ Budgets/Default.json           default budget (merged under the project's)
│  ├─ Scripts/                       command-line entry points (PowerShell)
│  │  ├─ RunBenchmark.ps1, RunAudit.ps1
│  │  └─ CoDevKitCommon.ps1          shared helpers (engine resolution)
│  └─ Docs/
└─ CoDevKitMCP/                      optional bridge plugin (UE 5.8+)
   └─ Source/CoDevKitMCP/            registers UCoDevKitToolset with ToolsetRegistry / Unreal MCP
```

## Modules

| Module | Type | Loading | Responsibility |
|---|---|---|---|
| `CoDevKit` | Runtime | Default | Benchmark runner (`codev.bench`), frame sampling and summaries. No editor dependencies, so it runs in `-game`, PIE and packaged Development builds. |
| `CoDevKitEditor` | Editor | PostEngineInit | `UCoDevKitEditorLibrary`: editor frame capture, background-throttle control, `DescribeMaterial` (compile-free material inspection), `IsInteractiveEditor`. Native helpers for audit/fix live here. |
| `codevkit` (Python) | Editor | — | Audit rules, fixes, reports, benchmark-camera helpers. Imported from the editor Python console, Editor Utility Widgets, commandlets and the MCP bridge. |
| `CoDevKitMCP` | Editor | PostEngineInit | Separate plugin. `UCoDevKitToolset` (ToolsetRegistry) → tools for agents. Depends on UE 5.8's experimental ToolsetRegistry/ModelContextProtocol, which is why it is not part of the core. |

## Design rules

1. **The core must drop into older partner projects.** No experimental plugins in `CoDevKit`.
   Anything tied to UE 5.8-only systems goes in a separate plugin (`CoDevKitMCP`).
2. **C++ where it must, Python where TAs extend.**
   - C++: anything that runs in `-game` (benchmark), touches engine internals (stat globals, editor settings
     not exposed to Python), or is performance-critical over tens of thousands of objects.
   - Python: audit rules, fixes, report generation — the parts a partner's TA will want to read and extend.
3. **One implementation, many front ends.** The artist UI, Python, CI scripts and the MCP bridge all call the
   same library functions. The MCP toolset is a thin wrapper, never a second implementation.
4. **Measure outside the editor.** Before/after numbers come from the standalone benchmark only. Editor capture
   exists for quick checks and is labelled as indicative.
5. **Every destructive action is previewable and undoable** (Fix module): dry-run report first, transactions for
   undo, and backups for operations that can't be transacted.
6. **Outputs are files, not screenshots of panels.** JSON for machines (compare, CI), Markdown/HTML for people,
   PNGs for evidence. Everything under `<Project>/Saved/CoDevKit/`.
7. **Budgets are data.** Per-project JSON with plugin defaults, so a partner can review and version it.

## Headless execution

Audits (and later fixes) run in `UnrealEditor-Cmd -run=pythonscript -script="<cli.py> <args>"` with `-nullrhi`.
Lessons baked into the design:

- Unreal runs `-script=` files without `__name__ == "__main__"`; `cli.py` checks `__package__` instead.
- `print()` goes to the log at *Log* verbosity; scripts need `-FullStdOutLogOutput` to see it on stdout.
  `cli.py` prints one `CODEVKIT_RESULT {json}` line that wrappers parse.
- Material Editor statistics crash in commandlets with rendering on and return zeros with `-nullrhi` →
  instruction-count rules run only interactively (`IsInteractiveEditor`).
- Some reflection-heavy Python calls are unsafe in 5.8 (looping all `EMaterialProperty` values through
  `MaterialEditingLibrary`), so material inspection is native C++.

## Output locations

| Path | Written by |
|---|---|
| `<Project>/Saved/CoDevKit/Audit/<label>_<timestamp>.{json,md,html}` | `codevkit.audit.run` / `RunAudit.ps1` |
| `<Project>/Saved/CoDevKit/Bench/<label>_<timestamp>.json` | `codev.bench` |
| `<Project>/Saved/CoDevKit/Bench/<label>_<timestamp>_<Shot>.png` | `codev.bench` |
| `<Project>/Saved/Logs/CoDevKitBench_<label>.log` | `RunBenchmark.ps1` (engine log of the run) |
