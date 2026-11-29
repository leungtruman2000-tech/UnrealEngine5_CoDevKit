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

	/**
	 * Describes the foliage of a world, one entry per foliage type per Instanced Foliage Actor, as a JSON array:
	 * [{ "type", "is_asset", "mesh", "instances", "bounds_radius", "scale_max",
	 *    "cull": [start, end], "cast_shadow", "wpo_disable_distance", "collision_profile", "collision_enabled",
	 *    "materials": [...] }]
	 * Foliage settings live on the foliage type (the component copies them), so fixes change the type.
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Audit")
	static FString DescribeFoliage(UWorld* World);

	/**
	 * Set a foliage type's collision: a named profile (e.g. "NoCollision"), or — when Profile is "Custom"/None — only
	 * the collision-enabled state (ECollisionEnabled value), keeping custom responses. Python can't reach FBodyInstance.
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Fix")
	static bool SetFoliageTypeCollision(UObject* FoliageType, FName Profile, int32 CollisionEnabled);

	/**
	 * Compile a material for the current shader platform and return its compile errors (empty = compiles). Used to
	 * verify retrofits: a material that fails to translate renders the default material in game, and -game logs no reason.
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Retrofit")
	static TArray<FString> GetMaterialCompileErrors(UMaterialInterface* Material);

	/** Package names of the streaming sublevels a world references (loaded or not). */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Fix")
	static TArray<FString> GetStreamingLevelPackages(UWorld* World);

	/**
	 * Point a world's streaming levels at other packages: OldPackages[i] -> NewPackages[i] (e.g. a level copy that
	 * should stream copies of its sublevels, not the originals). Streaming settings are kept. Returns how many changed.
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Fix")
	static int32 RetargetStreamingLevels(UWorld* World, const TArray<FString>& OldPackages, const TArray<FString>& NewPackages);

	/** Push a foliage type's settings to its instance components in every Instanced Foliage Actor of World. */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Fix")
	static int32 RefreshFoliageType(UWorld* World, UObject* FoliageType);
};
