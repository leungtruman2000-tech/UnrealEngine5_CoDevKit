#pragma once

#include "CoreMinimal.h"
#include "Kismet/BlueprintFunctionLibrary.h"

#include "CoDevKitInstancing.generated.h"

class UWorld;

/** Options for UCoDevKitInstancing::InstanceRepeatedMeshes. */
USTRUCT(BlueprintType)
struct CODEVKITEDITOR_API FCoDevKitInstancingOptions
{
	GENERATED_BODY()

	/** Only meshes placed at least this many times (as eligible StaticMeshActors) are instanced. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "CoDevKit")
	int32 MinCopies = 50;

	/** Instances are grouped into one actor per square cell of this size (cm) — keeps bounds tight for culling/streaming. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "CoDevKit")
	float CellSize = 5000.f;

	/** Report what would change without modifying the level. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "CoDevKit")
	bool bDryRun = true;

	/** Actors with this tag are never touched. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "CoDevKit")
	FName IgnoreTag = TEXT("CoDevKit:Ignore");

	/** Outliner folder for the created actors. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "CoDevKit")
	FString Folder = TEXT("CoDevKit/Instanced");
};

/**
 * CoDevKit Fix: convert repeated StaticMeshActors into instanced static mesh components.
 *
 * Eligible actors: AStaticMeshActor with a mesh, static mobility, no actor tags, no attached children, no
 * components besides its StaticMeshComponent, not tagged IgnoreTag. Everything else is skipped and counted
 * with a reason.
 *
 * Grouping key: level, spatial cell, mesh, mirrored (negative determinant) or not, and the exported values of
 * every per-component render/collision property CoDevKit copies (see CopiedProperties in the .cpp) — so no
 * per-actor setting is silently lost. Nanite meshes use UInstancedStaticMeshComponent (Nanite culls per
 * instance); non-Nanite meshes use UHierarchicalInstancedStaticMeshComponent (per-instance LOD/culling).
 *
 * Applying is a single editor transaction (undoable in the editor).
 */
UCLASS()
class CODEVKITEDITOR_API UCoDevKitInstancing : public UBlueprintFunctionLibrary
{
	GENERATED_BODY()
public:
	/**
	 * Plans (bDryRun) or applies the conversion in the editor world. Returns a JSON report:
	 * { "dry_run", "eligible_actors", "instanced_actors", "meshes": [...], "skipped": {reason: count},
	 *   "groups", "cells", "created_actors", "created_components", "copied_properties": [...] }
	 */
	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Fix")
	static FString InstanceRepeatedMeshes(const FCoDevKitInstancingOptions& Options);
};
