# Budget files

A budget is the contract for a project: what the content may cost, and which rules the audit enforces.
It is plain JSON so a partner can review it, diff it, and keep it in version control.

## Where budgets come from

Merged in this order (later wins; objects merge key by key, lists and values replace):

1. `Plugins/CoDevKit/Budgets/Default.json` — plugin defaults (conservative current-gen open world).
2. `<Project>/Config/CoDevKit/Budget.json` — the project's own budget. **Only put what you change.**
3. `-Budget <file>` / `budget_path=` — an extra file for a one-off run (e.g. a stricter Switch 2 pass).

The audit report lists the files it used.

## Example project budget

```json
{
	"schema": 1,
	"name": "City slice — console budget",
	"scope": { "content_roots": ["/Game/City"], "exclude_paths": ["/Game/City/Dev"] },
	"rules": {
		"level.repeated_mesh_actors": { "min_copies": 20 },
		"textures.max_size": { "max": 2048, "allow_patterns": ["*/Hero/*", "*_Hero_*"] },
		"textures.memory_total": { "max_mb": 384 },
		"materials.instruction_count": { "severity": "error" },
		"level.grouping_actors": { "enabled": false }
	}
}
```

## Top-level keys

| Key | Meaning |
|---|---|
| `schema` | Budget format version (currently `1`). |
| `name`, `description` | Shown in reports. |
| `scope.content_roots` | Content paths the project owns (default `["/Game"]`). |
| `scope.exclude_paths` | Paths to ignore (developer folders, collections). |
| `scope.ignore_actor_tag` | Actors with this tag are skipped by the audit (default `CoDevKit:Ignore`). |
| `frame_targets` | Per-tier frame budgets (ms) used by benchmark comparison. |
| `rules` | One entry per rule id — see [Audit.md](Audit.md#rules). |

## Rule entries

Every rule accepts:

| Key | Meaning |
|---|---|
| `enabled` | `false` turns the rule off (listed as disabled in the report). |
| `severity` | `error`, `warning` or `info`. `RunAudit.ps1 -FailOn` uses it for exit codes. |
| `why` | One-line rationale shown in reports — write it for the partner's artists. |

plus the rule's own thresholds (`max`, `min_copies`, `allow_patterns`, …) listed in [Audit.md](Audit.md#rules).

## Tips

- Keep the project budget short — only overrides. The defaults stay readable in one place.
- Put the **why** in your words when you change a threshold; it's what the partner reads in the report.
- Use a separate `-Budget` file for platform passes (e.g. `Budget.Switch2.json`) rather than editing the main one.
