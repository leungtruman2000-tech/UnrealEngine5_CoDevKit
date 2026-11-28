# CoDevKit MCP Bridge

Optional plugin that exposes [CoDevKit](../CoDevKit/README.md) to AI agents through Unreal Engine's
built-in **Model Context Protocol** server (UE 5.8+, experimental). Everything it does is also available
without AI through CoDevKit's Blueprint/Python API — this is a thin wrapper, not a second implementation.

## Requirements

- UE 5.8+ with the **Unreal MCP** (`ModelContextProtocol`) and **ToolsetRegistry** plugins (enabled as dependencies).
- CoDevKit enabled.

## Setup

1. Copy `CoDevKitMCP/` into `<Project>/Plugins/` and enable it.
2. Start the MCP server automatically — `Config/DefaultEditorPerProjectUserSettings.ini`:
   ```ini
   [/Script/ModelContextProtocolEngine.ModelContextProtocolSettings]
   bAutoStartServer=True
   ServerPortNumber=8000
   ServerUrlPath=/mcp
   ```
   (or run `ModelContextProtocol.StartServer` in the editor console).
3. Point your MCP client at `http://127.0.0.1:8000/mcp` (HTTP transport). For Claude Code, add to `~/.claude.json`:
   ```json
   "mcpServers": { "unreal-mcp": { "type": "http", "url": "http://127.0.0.1:8000/mcp" } }
   ```
   or run `ModelContextProtocol.GenerateClientConfig ClaudeCode` in the editor to write a project `.mcp.json`.

The server only runs while the editor is open.

## Tools — toolset `CoDevKitMCP.CoDevKitToolset`

Unreal MCP uses tool search by default: agents call `list_toolsets`, `describe_toolset`, then `call_tool`
with `toolset_name: "CoDevKitMCP.CoDevKitToolset"`.

| Tool | Arguments | Returns |
|---|---|---|
| `RunPython` | `code` | `{"success", "output"}` — runs with the full `unreal` API and the `codevkit` package |
| `ExecConsoleCommand` | `command` | Text the command printed (some commands only write to the log) |
| `StartFrameCapture` | `numFrames`, `warmupFrames` | — |
| `GetFrameCapture` | — | Status + frame stats JSON |
| `SetBackgroundThrottle` | `bEnabled` | — (turn off while an agent drives an unfocused editor) |

## Notes for agent workflows

- **Big payloads:** avoid Epic's `GetVisibleActors` and `CaptureViewport` on heavy levels (megabytes of output).
  Summarise in `RunPython` instead, and write images to disk with `codevkit.bench.screenshot`.
- **Live Coding:** `ExecConsoleCommand("LiveCoding.Compile")` patches function bodies without a restart.
  New modules/UCLASSes/UFUNCTIONs need a full build with the editor closed.
- **Timings:** editor capture is indicative. For numbers, close the editor and run
  `Plugins/CoDevKit/Scripts/RunBenchmark.ps1`.

## Security

`RunPython` and `ExecConsoleCommand` execute arbitrary code in the editor. The MCP server listens on
`127.0.0.1` only; don't expose it beyond the local machine, and only enable this plugin in development projects.
