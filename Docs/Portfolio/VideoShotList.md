# CoDevKit — video shot list (≈ 2:30)

Record the editor at 1920×1080 (Windows: Win+Alt+R with Xbox Game Bar, or OBS). Open
`Demo_scene_Abandoned_Hong-Kong` (the original) for shots 1–4 and the `_CDK` level for 5–8. Keep each take short;
cut in an editor. No narration needed — the on-screen captions in brackets can be added as titles.

| # | Time | What to show | How | Caption |
|---|---|---|---|---|
| 1 | 0:00–0:12 | Fly down Hero Street | Viewport, slow camera move | *A partner's level: 76,316 actors, render-thread bound* |
| 2 | 0:12–0:30 | Audit | Tools › CoDevKit Audit & Fix → **Audit open level**; scroll the findings; click a row to show why/fix | *15 budget rules in seconds* |
| 3 | 0:30–0:50 | Fix: instancing | Select the *repeated meshes* row → **Preview fix** (list) → **Apply fix…** → summary "errors 4 → 2" | *Dry run, apply to a copy, re-audit* |
| 4 | 0:50–1:05 | Numbers | Open `Docs/Report/index.html` → the render-thread chart and texture-memory table | *Render thread −25 %, texture memory −40 %, same pixels* |
| 5 | 1:05–1:15 | Zero errors | `_CDK` level → Audit → 0 errors; optional: terminal `RunCI.ps1` → PASS | *Same rules on save and in CI* |
| 6 | 1:15–1:45 | Weather | Tools › CoDevKit Retrofit → controls: Rain 1 (watch it soak), Puddles, ripples close-up on the street, then the shop overhang staying dry | *Weather retrofitted into their materials; sheltered spots stay dry* |
| 7 | 1:45–2:10 | Age | Age 0 → 1 (signs bleach, shutters grime), then Dust 0 → 0.7 (builds up from crevices) and Snow | *Ageing: sun fade, grime, moss, rust, dust* |
| 8 | 2:10–2:30 | Cost | Report → weather/age cost table (Low/Medium free, High +0.15–0.5 ms) | *Measured per platform tier* |

Tips:
- Before recording: Retrofit tab → set **Wet From Rain** on and **Soak Time** to ~8 s so shot 6 soaks on camera.
- Set **Wet Roughness** to 0.08 for the most visible reflections in shot 6.
- Turn off Discord / overlays; the viewport's "Realtime" must be on.
- End frame: the repo URL and "CoDevKit — UE5 co-dev toolkit".
