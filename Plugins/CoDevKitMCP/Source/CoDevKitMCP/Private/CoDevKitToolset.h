#pragma once

#include "CoreMinimal.h"
#include "ToolsetRegistry/ToolsetDefinition.h"

#include "CoDevKitToolset.generated.h"

/// CoDevKit tools for agents: run editor Python (full `unreal` API, including the `codevkit`
/// package) and console commands, and capture frame statistics in the editor.
/// For before/after performance numbers use the standalone benchmark instead
/// (Plugins/CoDevKit/Scripts/RunBenchmark.ps1) — editor timings are indicative only.
UCLASS()
class UCoDevKitToolset : public UToolsetDefinition
{
	GENERATED_BODY()
public:
	/*
	 * Runs an editor console command (e.g. "stat unit", "r.ScreenPercentage 100", "ListTextures")
	 * in the editor world and returns any text it printed.
	 * @param Command The console command line to execute.
	 * @return Text written by the command to its output device (may be empty; some commands only log).
	 */
	UFUNCTION(meta = (AICallable))
	static FString ExecConsoleCommand(const FString& Command);

	/*
	 * Executes Python in the editor with the full `unreal` API and the `codevkit` package available.
	 * Multi-line code is supported. print() output and errors are returned.
	 * @param Code Python source code to execute.
	 * @return JSON with "success" and "output" (combined print/log output).
	 */
	UFUNCTION(meta = (AICallable))
	static FString RunPython(const FString& Code);

	/*
	 * Starts sampling editor frame statistics every frame, discarding WarmupFrames first.
	 * Read the result with GetFrameCapture once enough frames have passed.
	 * @param NumFrames Number of frames to sample (e.g. 300).
	 * @param WarmupFrames Frames to skip first so streaming and shader hitches settle.
	 */
	UFUNCTION(meta = (AICallable))
	static void StartFrameCapture(int32 NumFrames = 300, int32 WarmupFrames = 60);

	/*
	 * Returns the frame capture status and, once frames were sampled, avg/median/p95/max for frame,
	 * game, render, RHI and GPU time (ms), draw calls and primitives.
	 * @return JSON with "status" ("idle" | "warmup" | "running" | "done") and stats.
	 */
	UFUNCTION(meta = (AICallable))
	static FString GetFrameCapture();

	/*
	 * Enables or disables the editor's "Use Less CPU when in Background" setting. Disable it while
	 * an agent drives the editor, otherwise the editor slows down whenever its window is unfocused.
	 * @param bEnabled True to throttle in the background (editor default), false to run at full speed.
	 */
	UFUNCTION(meta = (AICallable))
	static void SetBackgroundThrottle(bool bEnabled);
};
