#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"

#include "CoDevKitEditorLibrary.generated.h"

class UMaterialParameterCollection;

/**
 * Editor utilities for CoDevKit. Callable from Blueprint (Editor Utility Widgets),
 * Python (`unreal.CoDevKitEditorLibrary`) and the CoDevKitMCP bridge.
 */
UCLASS()
class CODEVKITEDITOR_API UCoDevKitEditorLibrary : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()
public:
	/**
	 * Starts sampling frame statistics in the editor every frame, discarding WarmupFrames first.
	 * Editor timings are indicative only (editor UI and tooling share the frame) — use the
	 * standalone benchmark (codev.bench / Scripts/RunBenchmark.ps1) for before/after numbers.
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Profiling")
	static void StartFrameCapture(int32 NumFrames = 300, int32 WarmupFrames = 60);

	/** Returns "idle", "warmup", "running" or "done". */
	UFUNCTION(BlueprintPure, Category = "CoDevKit|Profiling")
	static FString GetFrameCaptureStatus();

	/**
	 * Returns the capture as JSON: {"status", "frames", "target", and when frames were sampled
	 * frame_ms/game_ms/render_ms/rhi_ms/gpu_ms/draw_calls/primitives with avg/median/p95/max}.
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Profiling")
	static FString GetFrameCaptureJson();

	/**
	 * Enables or disables the editor's "Use Less CPU when in Background" setting (saved to config).
	 * Disable it while capturing or running scripted work with the editor unfocused.
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Editor")
	static void SetBackgroundThrottle(bool bEnabled);

	/** Whether "Use Less CPU when in Background" is enabled. */
	UFUNCTION(BlueprintPure, Category = "CoDevKit|Editor")
	static bool GetBackgroundThrottle();

	/**
	 * True in an interactive editor session; false in commandlets (headless audits/CI).
	 * Some data (e.g. compiled shader instruction counts) is only available interactively.
	 */
	UFUNCTION(BlueprintPure, Category = "CoDevKit|Editor")
	static bool IsInteractiveEditor();

	/**
	 * Describes a base material as JSON, without compiling shaders (safe in commandlets):
	 * { "path", "domain", "blend_mode", "shading_models": [...], "two_sided", "used_with_nanite",
	 *   "connected_inputs": ["MP_BaseColor", ...],
	 *   "expressions": { "total", "texture_samples", "custom", "function_calls", "by_class": {...} } }
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Audit")
	static FString DescribeMaterial(UMaterial* Material);

	/**
	 * Make sure a Material Parameter Collection has a scalar parameter called Name (Retrofit).
	 * Existing parameters keep their ID (materials reference them by GUID); new ones get a fresh GUID, which
	 * Python can't do (FCollectionScalarParameter::Id is protected). Returns true if the collection changed.
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Retrofit")
	static bool EnsureCollectionScalarParameter(UMaterialParameterCollection* Collection, FName Name, float DefaultValue = 0.f);

	/** Vector counterpart of EnsureCollectionScalarParameter. */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Retrofit")
	static bool EnsureCollectionVectorParameter(UMaterialParameterCollection* Collection, FName Name, FLinearColor DefaultValue);

	/**
	 * Clear the unsaved-changes flag of the package an object lives in. Used after a level fix has been saved as a
	 * copy: the fixed content is still in the original level's package in memory, and must never be saved over it.
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Editor")
	static void ClearPackageDirtyFlag(UObject* Object);

	/** Names of a collection's scalar parameters followed by "|<guid>", for verification. */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Retrofit")
	static TArray<FString> DescribeCollection(UMaterialParameterCollection* Collection);
};
