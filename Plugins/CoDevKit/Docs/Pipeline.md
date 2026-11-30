# Pipeline — budgets enforced where people work

An audit report tells a TA what's wrong once. A studio needs the same rules **in front of the artist** while they
work and **on the build machine** for every change. CoDevKit puts one rule set in three places:

| Where | What runs | Who sees it |
|---|---|---|
| **On save** (and Validate Assets, changelist submit) | `UCoDevKitValidator` — Unreal Data Validation | The artist, in the Message Log, the moment they save |
| **Editor panel** (Tools › CoDevKit) | Audit the open level / validate selected assets | Artists and TAs, on demand |
| **Build machine** | `Scripts/RunCI.ps1` — validate assets + audit levels, JUnit XML | The team, as test results on every build |

All three use the audit's rule functions and the project budget (`Config/CoDevKit/Budget.json` over the plugin
defaults), so a save-time message, a panel row, a CI failure and an audit finding always agree — change a threshold
once and every place follows.

## On save: Data Validation

`UCoDevKitValidator` (C++, `CoDevKitEditor`) is a standard `UEditorValidatorBase`. Unreal finds it automatically and
runs it for **textures, static meshes, materials and material instances** under `/Game` (the budget's
`scope.content_roots` / `exclude_paths` narrow it further):

- whenever the asset is saved (Project Settings › Data Validation › *Validate On Save*, on by default),
- from **right-click › Asset Actions › Validate Assets** in the Content Browser,
- on changelist submit, and in the `DataValidation` commandlet.

It calls `codevkit.validate.asset_b64(path)`, which builds the audit's facts for that one asset (a mesh with its
materials, a material instance with its master, a texture), runs the audit's asset rules (`meshes.*`,
`materials.*`, `textures.*`; level totals and editor-only rules excluded) and keeps the findings about that asset.
Budget **errors fail validation**; **warnings** are reported but don't block. Example from Hong Kong:

```
Error:   SM_fabric.uasset: [CoDevKit meshes.nanite_unsupported_material] MI_Fabric_1 (translucent) — Why: Nanite only
         supports opaque and masked materials… — Fix: Disable Nanite on these meshes (with LODs), or switch the material
         to masked/opaque.
Warning: T_Concrete.uasset: [CoDevKit textures.max_size] 4096x4096 (10.7 MB est.) — Why: 4K should be reserved for hero
         surfaces… (automatic: RunFix.ps1 -Fix texture_max_size)
```

Turn it off per project: `DefaultEditor.ini` → `[/Script/CoDevKitEditor.CoDevKitValidator]` `bIsEnabled=False`.
The budget is re-read when its file changes, so a TA can tune thresholds without restarting the editor.

## Editor panel

**Tools › CoDevKit** opens a dockable tab:

- **Audit open level** — every rule on the open level and the assets it uses; one row per offending asset.
- **Validate selected assets** — the save-time rules on whatever is selected in the Content Browser.
- Selecting a row shows the rule's *why*, the fix, and the automatic fix if there is one; **double-click** jumps to
  the asset in the Content Browser. **Open report** opens the audit's HTML report.

**Fixing from the panel** (no console, no scripts). Select a finding that has an automatic fix, then:

| Button | What happens |
|---|---|
| **Preview fix** | Dry run: the list shows exactly what would change (meshes → instanced components, textures → new max size and MB, instances → child master). Nothing is modified. |
| **Apply fix…** | A confirmation explains where the change goes, then the fix runs with a progress dialog and the level is re-audited: the summary shows *errors 4 → 2, warnings 5 → 3*. |
| **Undo last fix** | Asset fixes (textures, material overrides) are restored from their backup record; level fixes reopen the original level. |

Level fixes (instancing, empty actors) **never modify the original level**: the result is saved as `<Level>_CDK`,
the original is marked clean in memory (so nothing can save fixed content over it), and the copy is opened. If a
`_CDK` copy is already open, the fix runs on it in place. Asset fixes change shared assets in place, backed up first.
The undo history (`Saved/CoDevKit/Fix/panel_history.json`) survives editor restarts.

**Retrofit has its own tab:** **Tools › CoDevKit Retrofit** (the audit tab is **Tools › CoDevKit Audit & Fix**). It works
on the master materials the open level uses and lists them with their status:

| Control | What happens |
|---|---|
| Feature picker | `weather` (wet, puddles, snow, ripples, rain mask) or `age` (sun fade, grime, streaks, moss, rust, dust, ash) |
| **Preview** | Lists each master: would retrofit / already retrofitted / skipped and why (e.g. translucent), with its instance count |
| **Apply…** | Confirmation, then the function node is added to every eligible master (backed up; shaders compile afterwards) |
| **Remove…** | Takes the feature out again and restores the original connections; other features stay |
| **Add Weather Controller** | Places the controller on the ground under the camera (or selects the existing one) — its sliders drive both features |

Below the list, the tab shows the level's **Weather Controller settings in place** — Weather (wetness, puddles, snow,
rain, wet roughness), Rain (soak / fill / dry times and the live rain wetness), Rain Mask (size, ignore tag, Capture) and
Age (age, sun fade, grime, streaks, moss, rust, dust, ash, wind, sun). It finds the controller itself and follows
level changes; edits go to the actor (live in the viewport, Ctrl+Z, saved with the level). With no controller in the
level it says so — Add Weather Controller places one and its settings appear.

Apply and Remove go into the same history as the fixes; **Undo last change** (Retrofit tab) or **Undo last fix** (Audit
& Fix tab) reverses the most recent one, whichever tab made it. Features keep their stacking order
(age under weather) however they're applied or undone.

The panel is a thin Slate front end (`SCoDevKitPanel`); its logic is `codevkit.panel` (Python), so studios can
change what it shows without recompiling.

## Build machine: `RunCI.ps1`

```powershell
Plugins\CoDevKit\Scripts\RunCI.ps1 -Project Game.uproject -Paths /Game/Environment -Maps /Game/Maps/City,/Game/Maps/Docks -OutDir ci-results
```

1. **Validate** every texture, mesh and material under `-Paths` (default: the budget's content roots).
2. **Audit** each map in `-Maps` (level-wide rules: repeated meshes, actor/primitive counts, texture memory …).

Outputs in `-OutDir`: `codevkit-validate.junit.xml` and `codevkit-audit.junit.xml` (publish as test results in
Jenkins, GitLab, TeamCity or GitHub Actions — each asset/rule is a test case, failures carry the why and the fix) and
`summary.md` (post as a build comment). Exit code **0** pass, **1** findings at or above `-FailOn` (default `error`),
**2** a step didn't run. Headless, no GPU needed.

On Hong Kong: 1,002 assets validated in 4 s, map audited, 24 s in total; fails on the three translucent-on-Nanite
fabric meshes (4 material slots) — the one issue left for an art decision.

## Files

| File | Role |
|---|---|
| `Source/CoDevKitEditor/…/CoDevKitValidator.{h,cpp}` | Data Validation validator |
| `Source/CoDevKitEditor/Private/SCoDevKitPanel.*`, `CoDevKitEditorModule.cpp` | Panel + Tools menu entry |
| `Source/CoDevKitEditor/Private/CoDevKitPython.*` | C++ → Python bridge (base64 JSON through `EvaluateStatement`) |
| `Content/Python/codevkit/validate.py` | Per-asset rules, CI run, JUnit/Markdown/JSON writers |
| `Content/Python/codevkit/panel.py` | Panel back end |
| `Scripts/RunCI.ps1` | Build-machine entry point |

## Driving the panels from the console

`codev.panel` runs the panels without clicks (demos, automated UI checks, docs screenshots):

```
codev.panel audit                      open Audit & Fix and run "Audit open level"
codev.panel retrofit                   open Retrofit and run "Preview"
codev.panel select 3 audit             select finding row 3 (shows why / fix, enables Preview fix)
codev.panel size 1500 860 audit        resize the tab's window
codev.panel shot audit D:/panel.png    save the tab exactly as Slate drew it
```

From an unattended editor: `UnrealEditor.exe <project> -unattended -ExecCmds="py <script>"`, where the script
schedules the commands with `unreal.register_slate_post_tick_callback` so the UI redraws between steps
(`-ExecutePythonScript` would end an unattended session as soon as the script returns).
