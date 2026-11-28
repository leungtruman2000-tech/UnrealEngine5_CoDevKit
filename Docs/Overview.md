# CoDevKit — Project Overview

*What we're building, why, how it works, and where it's going.*
Detailed tool docs live in [`Plugins/CoDevKit/README.md`](../Plugins/CoDevKit/README.md); day-to-day status in [`PROGRESS.md`](../PROGRESS.md).

---

## 1. The goal

Build **CoDevKit**, an Unreal Engine plugin that a **co-development technical artist** brings into a
partner studio's project to answer, quickly and reliably:

1. **What does this content cost at runtime?** (frame time per thread, GPU time, memory)
2. **Why?** (which content and settings cause it)
3. **What can we safely change?** (automated, previewable, undoable fixes)
4. **Did it work?** (before/after numbers you can trust)
5. **How do we add features without rebuilding their art?** (retrofitting shared material features like weather)

It's a portfolio piece for a Technical Artist role at Flix Interactive — a co-dev studio working on
open-world AAA games in UE5, across PS5, Xbox, Switch 2 and PC. The role asks for shaders/materials,
lighting, profiling and optimisation, streaming/LOD/memory, cross-platform scalability, asset
standards and budgets, tools and pipeline. CoDevKit is designed to demonstrate all of these on real,
third-party content.

**The tool is the product. Environments are the test cases.** The first is *Abandoned Hong Kong*
(Fab, 76k actors); more environments will follow to prove the tool generalises.

---

## 2. Runtime is what matters — how each part relates to it

For a game studio, "performance" means **runtime**: what the shipped game costs on the target hardware,
frame after frame. Everything in CoDevKit either **measures runtime** or **predicts runtime cost from
content**. They complement each other; neither replaces the other.

| | Static analysis (Audit) | Runtime measurement (Benchmark / Profile) |
|---|---|---|
| **What** | Reads assets and levels: actor/primitive counts, Nanite usage, material features, texture sizes/streaming | Runs the game and measures frame, game/render/RHI thread, GPU time, memory, hitches |
| **Answers** | *Why* it will cost, *which* assets, *how* to fix | *How much* it costs, on *this* hardware, at *this* quality tier |
| **Speed** | Seconds; no GPU needed | Minutes; needs the target hardware |
| **Where it runs** | Headless (CI), on every change | Standalone game process; dedicated runs |
| **Weakness** | Predictions — a rule can flag something that's cheap in practice | Tells you the total, not the cause |

Studios use both: static checks catch problems early and cheaply on every submit; runtime profiling
confirms the real cost and proves a fix worked. The CoDevKit loop is:

```
Audit (why/what)  →  Fix (change content)  →  Benchmark/Profile (how much, really)  →  Compare (did it work?)
       ↑______________________________________________________________________________________|
```

### Is the live editor "more runtime"?

**No — the opposite.** The live editor adds its own UI, tooling, editor-only data and background work
to every frame. On Hong Kong, editor captures spiked to 160 ms while the standalone game repeated within
±0.2–0.7 ms. That's why CoDevKit measures in a **standalone `-game` process with the editor closed**.
The closest-to-shipping numbers come from a **cooked Development/Test build** on the target device;
that's on the roadmap.

The live editor matters for a different reason: some **offline data** (like compiled shader statistics)
is only available there.

### Shader instruction counts: what they are and how much they matter

Instruction counts come from the **shader compiler** — they're an offline, static metric, not a runtime
measurement. They're a useful *proxy* (a master at 600 instructions is a red flag) but they don't account
for texture bandwidth, cache behaviour, occupancy, overdraw or how many pixels actually use the material.
Two materials with the same count can differ several times in real GPU cost.

So the plan is:
- **Keep instruction counts as a secondary check**, gathered when the audit runs inside the editor
  (via the editor or the MCP bridge) and skipped in headless CI runs.
- **Prioritise runtime GPU measurement**: per-pass GPU timings (base pass, shadows, Lumen, Nanite raster,
  translucency, post) per benchmark camera, plus shader-complexity and overdraw captures. That's what a
  runtime-focused TA actually uses to decide what to optimise.

---

## 3. What exists today (v0.8)

| Part | What it does | Runtime relevance |
|---|---|---|
| **Benchmark** (`codev.bench`, `RunBenchmark.ps1`) | Standalone game run through fixed cameras; per-shot frame/game/render/RHI/GPU ms, draw calls, primitives (median, p95, max); screenshots | **Direct runtime measurement** |
| **Runtime profiling** (benchmark options) | Per-shot GPU time per render pass (CSV profiler), VRAM/texture/render-target memory, PSO hitches, p99/spikes; debug-view screenshots incl. Nanite overdraw and raster mode; scalability tiers as platform proxies; optional Insights traces | **Direct runtime measurement of *where* the frame and memory go** |
| **Preflight + GPU telemetry** | Blocks runs on battery or with other apps using the GPU; flags runs where the GPU was clock-limited | Makes runtime numbers trustworthy — caught two bad runs that looked plausible |
| **Budget** (`Budgets/Default.json` + project override) | Frame targets per tier, thresholds per rule, with a written "why" | The contract runtime numbers and content are judged against |
| **Audit** (`RunAudit.ps1`, `codevkit.audit`) | 15 rules over the level and the assets it uses → HTML/Markdown/JSON report; headless in ~6 s | Predicts runtime cost: render-thread load (primitives), GPU path (Nanite raster mode, unsupported materials), memory (texture footprint, streaming) |
| **Compare** (`CompareRuns.ps1`, `codevkit.compare`) | Before/after from run sets: paired analysis for interleaved runs, drift detection for sequential ones, per-shot timings, GPU passes, memory, budget pass/fail per tier; audit-to-audit rule diffs. Rules validated with A/A and A/B tests | Turns runtime measurements into claims that survive machine noise and drift |
| **Fix** (`RunFix.ps1`, `codevkit.fix`) | Dry run → apply to a map copy → verify (audit diff, interleaved benchmark, image diff). Instancing of repeated meshes (Nanite-aware), empty/grouping actor cleanup | Changes content where the measurements point: on Hong Kong 76k → 8k actors, render thread −1 to −25% |
| **Retrofit** (`RunRetrofit.ps1`, `codevkit.retrofit`) | Inject a shared material function into existing masters (dry run, backup, revert); weather (wetness/puddles/snow) with a global parameter collection, controller actor and `codev.weather` | Measured on Hong Kong: the shader is free; wet gloss costs +1–1.4 ms in Lumen reflections, mostly recovered at gloss 0.45 |
| **Pipeline** (`UCoDevKitValidator`, Tools › CoDevKit, `RunCI.ps1`) | The same budget rules on save (Data Validation), in an artist panel, and on the build machine (JUnit) | Stops runtime-costly content at the source instead of finding it in a profile later |
| **MCP bridge** (optional) | Lets an AI agent drive the editor through the same APIs | Workflow speed, not runtime |

**Proof so far (Hong Kong):** the benchmark shows the level is **render-thread bound** (8.5–10.5 ms vs a 5 ms
budget) while draw calls are low (~95, Nanite). The audit explains why: **69,129 primitives** from **61,664
individual actors** of repeated meshes — exactly the kind of content that loads the render thread. The fix
(instancing) is therefore targeted at the measured bottleneck, not guessed.

Runtime profiling across tiers confirms it: on **Epic, High and Low** the render thread stays the bottleneck.
Low cuts the GPU ~60% (Lumen/shadows off) and the render thread ~45%, yet 5 of 6 shots stay over the 5 ms
render budget — **no quality setting fixes this level; only a content change does.** The GPU breakdown shows
TSR (~1 ms) as the largest single pass, Nanite itself only ~1 ms, and the Nanite debug views show overdraw and
software rasterisation where small props stack on facades.

---

## 4. How each part works (short version)

**Benchmark.** Cameras in the level carry a tag `Bench:<ShotName>`. The script launches the project as a
standalone game, a console command visits each camera, waits for streaming and shaders to settle, samples
300 frames from the engine's own stat counters, saves a screenshot and writes JSON. Before the run it checks
nothing else is using the GPU; during the run it logs the GPU clock so a throttled run is flagged.
→ [Benchmark docs](../Plugins/CoDevKit/Docs/Benchmark.md)

**Audit.** A headless editor (no window) loads the map. One pass collects facts: actors and components, the
meshes used (Nanite, triangles), their materials (blend mode, connected inputs, overrides — read in C++
because it's safer), and the textures those materials render with (size, compression, streaming, estimated
memory). Then small, pure-Python rules compare the facts with the budget and produce findings, each with
the reason it matters, how to fix it, and the automatic fix that will handle it.
→ [Audit docs](../Plugins/CoDevKit/Docs/Audit.md), [Budget docs](../Plugins/CoDevKit/Docs/Budget.md)

**Why C++ and Python both.** C++ for what must run in the game (benchmark), needs engine internals, or must be
crash-safe. Python for audit rules, fixes and reports — the parts a partner's TA will read and extend.
→ [Architecture](../Plugins/CoDevKit/Docs/Architecture.md)

---

## 5. The plan

Ordered by value to a runtime-focused TA. Each phase ends with docs, a changelog entry and a run on real content.

| # | Phase | What | Why it matters at runtime |
|---|---|---|---|
| ✅ 4 | **Runtime profiling** (done, v0.3) | Per-pass GPU timings (CSV profiler), memory, hitches (p99, spikes, PSO misses), debug views incl. Nanite overdraw/raster mode, scalability tiers, optional Insights traces | Shows *where* the GPU and memory go and how content scales across platforms |
| ✅ 3 | **Compare** (done, v0.4) | Run sets, interleaved recording + paired comparison, drift detection, per-pass GPU and memory deltas, audit diffs, budget pass/fail per tier | Turns measurements into trustworthy before/after claims |
| ✅ 5 | **Fix** (instancing v0.5; textures + child masters v0.7) | Previewable, undoable batch fixes: instance repeated meshes (HISM), remove empty/grouping actors, texture size/streaming rules, sanctioned child masters instead of MI overrides | Changes the content; the first fix (instancing) targets Hong Kong's measured render-thread bottleneck |
| ✅ 6 | **Retrofit** (weather done, v0.6) | Inject a shared material function into a project's existing masters (weather with a global controller), measured interleaved | Shader/material work + proof of cost: found the cost is Lumen reflections, not shader ALU |
| ✅ 7 | **Pipeline integration** (v0.8) | Audit rules as Unreal **Data Validation** validators (artists see problems on save/submit), editor panel for artists, CI mode | How studios actually enforce budgets day to day |
| 8 | **Cooked-build benchmark** | Run the benchmark in a packaged Development/Test build | Closest to shipping numbers |
| 9 | **Agent workflows** | Small, documented MCP workflows / Claude skill on top of the same APIs | Optional speed-up; the tool works without AI |
| ∞ | **More environments** | Each new environment the user brings: baseline → audit → fix → compare → case study | Proves the tool generalises |

The **interactive audit** (instruction counts, and finding the source of the vertex-shader texture samples on
Hong Kong's master material) is a small task that can be done any time the editor is open.

---

## 6. How we'll know it works

- **Numbers you can trust:** every claimed improvement exceeds the measured noise across ≥3 runs per side,
  and all runs pass the preflight/telemetry checks.
- **Targeted fixes:** each fix addresses a bottleneck the benchmark measured and the audit explained.
- **Generalises:** the same budget and scripts work on every environment with no code changes.
- **Readable by others:** a partner's artist can read a report and know what to do; a TA can add a rule
  by following the docs.
- **Runtime evidence for the portfolio:** per-tier before/after tables, per-pass GPU breakdowns, screenshots,
  and a short write-up per environment in `Docs/CaseStudies/`.

---

## 7. Where things are

| Path | Contents |
|---|---|
| `Plugins/CoDevKit/` | Core plugin: runtime + editor modules, Python package, scripts, budgets, docs |
| `Plugins/CoDevKitMCP/` | Optional AI-agent bridge (UE 5.8+) |
| `Docs/Overview.md` | This document |
| `Docs/CaseStudies/` | Per-environment results |
| `PROGRESS.md` | Live tracker: status, findings, decisions, next step |
| `Saved/CoDevKit/Bench`, `Saved/CoDevKit/Audit` | Benchmark and audit outputs (not version-controlled) |
