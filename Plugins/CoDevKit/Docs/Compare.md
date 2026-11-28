# Compare

Before/after you can defend in a review: benchmark **run sets** compared with an explicit, tested noise
rule, and audits compared rule by rule.

## Benchmark sets

### 1. Record — interleaved if you can

**Interleaved (recommended):** alternate the two configurations, A, B, A, B, …

```powershell
# Two maps (e.g. original vs. a fixed copy):
Plugins\CoDevKit\Scripts\RunBenchmark.ps1 -Project <.uproject> -Map /Game/Maps/City -Label before `
    -AltLabel after -AltMap /Game/Maps/City_Fixed -Repeat 3
# Or two tiers of the same map:
Plugins\CoDevKit\Scripts\RunBenchmark.ps1 -Project <.uproject> -Map <map> -Label epic -Tier Epic -AltLabel high -AltTier High -Repeat 3
```

**Sequential:** one set, change content, another set:

```powershell
...\RunBenchmark.ps1 -Project <.uproject> -Map <map> -Label before -Repeat 3
...\RunBenchmark.ps1 -Project <.uproject> -Map <map> -Label after  -Repeat 3
```

### 2. Compare

```powershell
Plugins\CoDevKit\Scripts\CompareRuns.ps1 -Project <.uproject> -Before before -After after -Open
```

Report: `<Project>/Saved/CoDevKit/Compare/bench_<before>_vs_<after>_<timestamp>.{json,md,html}`. The console
shows the summary, thread-timing table and budget check; the reports add GPU passes, memory and counts per shot.

### How a change is judged

Per shot and metric, the set value is the **median of the run medians**. The method is picked automatically:

| Method | When | Significant (✅ better / ❌ worse) when… |
|---|---|---|
| **Paired** | runs alternate A,B,A,B… with equal counts | every B run differs from its neighbouring A run **in the same direction, and every pair difference clears the floor on its own** |
| **Unpaired** | sets recorded one after the other | the run ranges **don't overlap**, the difference clears the floor, and **neither set drifts** by at least half the difference |

Otherwise: ≈ no significant change; 〰️ **drift** (a set trended steadily — the machine was settling — and the
trend is comparable to the change, so it can't be attributed); ? insufficient data (< 2 runs a side).

Floors: timings 0.1 ms and 1% (`-MinDeltaMs`, `-MinPct`), frame p99 0.5 ms and 5%, GPU passes 0.1 ms and 5%,
memory 16 MB and 2%.

### Why these rules — validated on Abandoned Hong Kong

Each rule exists because a simpler one failed a real test:

1. **Never compare single runs.** Single runs varied by up to 0.7 ms across sessions.
2. **CPU-side timings drift; GPU timings don't.** Six back-to-back Epic runs of identical content: GPU stable within
   ±0.2 ms, but the **render thread slid 11.1 → 10.4 → 9.6 → 8.3 ms** as the laptop settled after a restart.
3. **A/A test (same content, two sequential sets):** a plain "ranges don't overlap" rule reported 2 p99
   "improvements" and a GPU pass "regression" on identical content. With the p99/pass floors and drift detection:
   **0 better, 0 worse**, 2 marked drift.
4. **A/B test (Epic → High, sequential sets):** the plain rule reported the render thread **15% faster** — mostly
   drift. With drift detection: GPU ✅ better on all 6 shots (TSR −40%, deferred lighting −70%, Lumen reflections
   −30%, VRAM −17–20%, render-target pool −43%), game thread ≈ unchanged, render thread 〰️ drift — honest.
5. **Interleaving** cancels drift for CPU-side metrics; that's why paired comparison exists and is recommended.
6. **Paired A/A test (interleaved, identical content):** a "median of pair differences" rule reported **7 false
   regressions** (render +1.7–3.2%, one p99 +14%). Cause: one pair had a run disturbed as a whole (+0.4–1.0 ms on
   every shot) and with only 3 pairs, "all same sign" happens by chance 25% of the time per metric. Requiring
   **every pair to clear the floor on its own**: **0 better · 0 worse · 30 no change.**
7. **Paired A/B test (interleaved Epic → High):** **19 better · 0 worse** — GPU −19 to −28% on all 6 shots,
   render thread −2 to −6% on 5 of 6 (fewer shadow views), game thread unchanged. The render-thread effect that
   sequential sets could only call "drift" is now measurable.

More pairs make the paired rule both stricter against chance and more sensitive; 3 is the minimum, 5 is better
for small CPU-side effects.

### Run filtering and safety checks

- Runs with `"reliable": false` in their `.preflight.json` (GPU/CPU busy, battery, clock-locked GPU) are
  excluded; `-IncludeUnreliable` overrides.
- Runs without a sidecar (before the benchmark preflight existed) are "unverified" and excluded;
  `-IncludeUnverified` overrides.
- Warnings when runs differ in GPU, resolution, engine version or map, when sets have fewer than 3 runs, and when
  sets weren't interleaved.
- **Budget check:** if the after-set has a single tier, each shot's render/game/GPU time is checked against that
  tier's `frame_targets` in the project budget ([Budget.md](Budget.md)).

## Audits

```powershell
Plugins\CoDevKit\Scripts\CompareRuns.ps1 -Project <.uproject> -AuditBefore <a.json> -AuditAfter <b.json>
```

Per rule: **resolved** (finding gone), **new**, **improved** / **regressed** (its value or count went down/up),
**unchanged**; plus before/after of the summary metrics (errors, warnings, actors, primitives, meshes, materials,
textures, texture memory).

## Python

```python
from codevkit import compare
a = compare.load_set(bench_dir, "before"); b = compare.load_set(bench_dir, "after")
compare.interleaved(a, b)                                # True -> paired analysis
result = compare.compare_bench(a, b, budget)              # dict; see the JSON report
diff = compare.compare_audits(audit_a, audit_b)
```
