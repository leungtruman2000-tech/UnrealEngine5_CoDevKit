#include "CoDevKitInstancing.h"

#include "CoDevKitFrameStats.h"
#include "Components/HierarchicalInstancedStaticMeshComponent.h"
#include "Components/InstancedStaticMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "Dom/JsonObject.h"
#include "Dom/JsonValue.h"
#include "Editor.h"
#include "Engine/StaticMesh.h"
#include "Materials/MaterialInterface.h"
#include "Engine/StaticMeshActor.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "InstancedFoliageActor.h"
#include "ScopedTransaction.h"
#include "Subsystems/EditorActorSubsystem.h"
#include "UObject/UnrealType.h"

#define LOCTEXT_NAMESPACE "CoDevKitInstancing"

namespace CoDevKit::Instancing
{
	/**
	 * Per-component properties that define how a mesh renders and collides. Values are part of the grouping key
	 * and copied to the instanced component, so actors only share a component when all of these match.
	 * Names that don't exist in an engine version are ignored.
	 */
	static const TCHAR* CopiedProperties[] = {
		TEXT("OverrideMaterials"),
		TEXT("CastShadow"), TEXT("bCastDynamicShadow"), TEXT("bCastStaticShadow"), TEXT("bCastContactShadow"),
		TEXT("bAffectDynamicIndirectLighting"), TEXT("bAffectDistanceFieldLighting"), TEXT("bVisibleInRayTracing"),
		TEXT("bReceivesDecals"), TEXT("LightingChannels"),
		TEXT("bRenderCustomDepth"), TEXT("CustomDepthStencilValue"), TEXT("CustomDepthStencilWriteMask"),
		TEXT("bRenderInMainPass"), TEXT("bRenderInDepthPass"),
		TEXT("LDMaxDrawDistance"), TEXT("BoundsScale"),
		TEXT("bEvaluateWorldPositionOffset"), TEXT("WorldPositionOffsetDisableDistance"),
		TEXT("bVisible"), TEXT("bHiddenInGame"),
		TEXT("BodyInstance"), TEXT("bGenerateOverlapEvents"), TEXT("CanCharacterStepUpOn"),
	};

	static TArray<FProperty*> ResolveProperties(UClass* Class)
	{
		TArray<FProperty*> Out;
		for (const TCHAR* Name : CopiedProperties)
		{
			if (FProperty* Prop = Class->FindPropertyByName(Name))
			{
				Out.Add(Prop);
			}
		}
		return Out;
	}

	static FString PropertySignature(UStaticMeshComponent* Comp, const TArray<FProperty*>& Props)
	{
		FString Sig;
		for (FProperty* Prop : Props)
		{
			FString Value;
			Prop->ExportTextItem_InContainer(Value, Comp, nullptr, nullptr, PPF_None);
			Sig += Prop->GetName() + TEXT("=") + Value + TEXT(";");
		}
		return Sig;
	}

	struct FGroup
	{
		ULevel* Level = nullptr;
		FIntPoint Cell;
		UStaticMesh* Mesh = nullptr;
		bool bMirrored = false;
		UStaticMeshComponent* Template = nullptr;  // source of copied property values
		TArray<FTransform> Transforms;
		TArray<AActor*> Actors;
	};

	/** True when the mesh is Nanite and every effective material is opaque or masked (Nanite-compatible). */
	static bool RendersThroughNanite(UStaticMeshComponent* Comp, UStaticMesh* Mesh)
	{
		if (!Mesh || !Mesh->IsNaniteEnabled())
		{
			return false;
		}
		for (int32 Index = 0; Index < Comp->GetNumMaterials(); ++Index)
		{
			if (UMaterialInterface* Material = Comp->GetMaterial(Index))
			{
				if (!IsOpaqueOrMaskedBlendMode(Material->GetBlendMode()))
				{
					return false;
				}
			}
		}
		return true;
	}

	static FString CellLabel(const FIntPoint& Cell)
	{
		return FString::Printf(TEXT("CDK_Instanced_%d_%d"), Cell.X, Cell.Y);
	}
}

FString UCoDevKitInstancing::InstanceRepeatedMeshes(const FCoDevKitInstancingOptions& Options)
{
	using namespace CoDevKit::Instancing;
	TSharedRef<FJsonObject> Report = MakeShared<FJsonObject>();
	Report->SetBoolField(TEXT("dry_run"), Options.bDryRun);

	UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
	if (!World)
	{
		Report->SetStringField(TEXT("error"), TEXT("No editor world."));
		return CoDevKit::JsonToString(Report);
	}

	const TArray<FProperty*> Props = ResolveProperties(UStaticMeshComponent::StaticClass());
	TMap<FString, int32> Skipped;
	TMap<UStaticMesh*, TArray<AStaticMeshActor*>> ByMesh;
	int32 Eligible = 0;

	// 1. Eligibility
	for (TActorIterator<AStaticMeshActor> It(World); It; ++It)
	{
		AStaticMeshActor* Actor = *It;
		UStaticMeshComponent* Comp = Actor->GetStaticMeshComponent();
		auto Skip = [&Skipped](const TCHAR* Reason) { Skipped.FindOrAdd(Reason)++; };

		if (!Comp || !Comp->GetStaticMesh()) { Skip(TEXT("no mesh")); continue; }
		if (Actor->ActorHasTag(Options.IgnoreTag)) { Skip(TEXT("ignore tag")); continue; }
		if (Actor->Tags.Num() > 0) { Skip(TEXT("has actor tags (may be referenced by gameplay)")); continue; }
		if (Comp->Mobility != EComponentMobility::Static) { Skip(TEXT("not static mobility")); continue; }
		TArray<AActor*> Attached;
		Actor->GetAttachedActors(Attached);
		if (Attached.Num() > 0) { Skip(TEXT("has attached child actors")); continue; }
		TInlineComponentArray<UActorComponent*> Components(Actor);
		if (Components.Num() > 1) { Skip(TEXT("has extra components")); continue; }

		ByMesh.FindOrAdd(Comp->GetStaticMesh()).Add(Actor);
		++Eligible;
	}

	// 2. Grouping (only meshes with enough copies)
	TMap<FString, FGroup> Groups;
	TArray<TSharedPtr<FJsonValue>> MeshReport;
	int32 Instanced = 0;
	for (TPair<UStaticMesh*, TArray<AStaticMeshActor*>>& Pair : ByMesh)
	{
		if (Pair.Value.Num() < Options.MinCopies)
		{
			Skipped.FindOrAdd(TEXT("mesh below min_copies")) += Pair.Value.Num();
			continue;
		}
		TSet<FIntPoint> MeshCells;
		TSet<FString> MeshSigs;
		for (AStaticMeshActor* Actor : Pair.Value)
		{
			UStaticMeshComponent* Comp = Actor->GetStaticMeshComponent();
			const FTransform Xform = Comp->GetComponentTransform();
			const FVector Loc = Xform.GetLocation();
			const FIntPoint Cell(FMath::FloorToInt32(Loc.X / Options.CellSize), FMath::FloorToInt32(Loc.Y / Options.CellSize));
			const bool bMirrored = Xform.GetDeterminant() < 0.f;
			const FString Sig = PropertySignature(Comp, Props);
			const FString Key = FString::Printf(TEXT("%p|%d|%d|%s|%d|%s"), Actor->GetLevel(), Cell.X, Cell.Y,
				*Pair.Key->GetPathName(), bMirrored ? 1 : 0, *Sig);

			FGroup& Group = Groups.FindOrAdd(Key);
			if (!Group.Template)
			{
				Group.Level = Actor->GetLevel();
				Group.Cell = Cell;
				Group.Mesh = Pair.Key;
				Group.bMirrored = bMirrored;
				Group.Template = Comp;
			}
			Group.Transforms.Add(Xform);
			Group.Actors.Add(Actor);
			MeshCells.Add(Cell);
			MeshSigs.Add(Sig);
			++Instanced;
		}
		TSharedRef<FJsonObject> M = MakeShared<FJsonObject>();
		M->SetStringField(TEXT("mesh"), Pair.Key->GetPathName());
		M->SetNumberField(TEXT("actors"), Pair.Value.Num());
		M->SetNumberField(TEXT("cells"), MeshCells.Num());
		M->SetNumberField(TEXT("property_variants"), MeshSigs.Num());
		M->SetBoolField(TEXT("nanite"), Pair.Key->IsNaniteEnabled());
		MeshReport.Add(MakeShared<FJsonValueObject>(M));
	}
	MeshReport.Sort([](const TSharedPtr<FJsonValue>& A, const TSharedPtr<FJsonValue>& B)
	{
		return A->AsObject()->GetNumberField(TEXT("actors")) > B->AsObject()->GetNumberField(TEXT("actors"));
	});

	TSet<TPair<ULevel*, FIntPoint>> Cells;
	for (const TPair<FString, FGroup>& G : Groups)
	{
		Cells.Add(TPair<ULevel*, FIntPoint>(G.Value.Level, G.Value.Cell));
	}

	// 3. Apply
	int32 CreatedActors = 0, CreatedComponents = 0, NaniteComponents = 0, FallbackComponents = 0;
	if (!Options.bDryRun && Groups.Num() > 0)
	{
		const FScopedTransaction Transaction(LOCTEXT("InstanceRepeatedMeshes", "CoDevKit: Instance Repeated Meshes"));
		TMap<TPair<ULevel*, FIntPoint>, AActor*> CellActors;
		TArray<AActor*> ToDestroy;

		for (TPair<FString, FGroup>& Pair : Groups)
		{
			FGroup& Group = Pair.Value;
			AActor*& CellActor = CellActors.FindOrAdd(TPair<ULevel*, FIntPoint>(Group.Level, Group.Cell));
			if (!CellActor)
			{
				FActorSpawnParameters Params;
				Params.OverrideLevel = Group.Level;
				Params.ObjectFlags |= RF_Transactional;
				CellActor = World->SpawnActor<AActor>(AActor::StaticClass(), FTransform::Identity, Params);
				USceneComponent* Root = NewObject<USceneComponent>(CellActor, TEXT("Root"), RF_Transactional);
				Root->SetMobility(EComponentMobility::Static);
				CellActor->SetRootComponent(Root);
				CellActor->AddInstanceComponent(Root);
				Root->RegisterComponent();
				CellActor->SetActorLabel(CellLabel(Group.Cell));
				CellActor->SetFolderPath(*Options.Folder);
				++CreatedActors;
			}

			// Only components that actually render through Nanite get a plain ISM (Nanite culls per instance and never
			// takes part in HW occlusion). A Nanite mesh with a translucent (effective) material falls back to the
			// classic pipeline: as a plain ISM it would have no per-instance culling and be occlusion-tested as one huge
			// box — measured on Hong Kong as periodic 2x frame spikes. Those get a HISM instead.
			const bool bRendersNanite = RendersThroughNanite(Group.Template, Group.Mesh);
			UClass* ComponentClass = bRendersNanite ? UInstancedStaticMeshComponent::StaticClass() : UHierarchicalInstancedStaticMeshComponent::StaticClass();
			(bRendersNanite ? NaniteComponents : FallbackComponents)++;
			const FString Name = FString::Printf(TEXT("%s%s_%d"), *Group.Mesh->GetName(), Group.bMirrored ? TEXT("_Mirrored") : TEXT(""), CreatedComponents);
			UInstancedStaticMeshComponent* ISM = NewObject<UInstancedStaticMeshComponent>(CellActor, ComponentClass, *Name, RF_Transactional);
			for (FProperty* Prop : Props)
			{
				Prop->CopyCompleteValue_InContainer(ISM, Group.Template);
			}
			ISM->SetMobility(EComponentMobility::Static);
			ISM->SetStaticMesh(Group.Mesh);
			ISM->SetupAttachment(CellActor->GetRootComponent());
			CellActor->AddInstanceComponent(ISM);
			ISM->RegisterComponent();
			ISM->AddInstances(Group.Transforms, /*bShouldReturnIndices*/ false, /*bWorldSpace*/ true, /*bUpdateNavigation*/ false);
			++CreatedComponents;
			// Foliage painted onto these actors is based on their components; deleting the actors would delete that
			// foliage too (the foliage actor follows its bases). Re-base it on the instanced component first.
			for (AActor* Source : Group.Actors)
			{
				AStaticMeshActor* SMA = Cast<AStaticMeshActor>(Source);
				if (UStaticMeshComponent* SourceComp = SMA ? SMA->GetStaticMeshComponent() : nullptr)
				{
					AInstancedFoliageActor::MoveInstancesToNewComponent(World, SourceComp, ISM);
				}
			}
			ToDestroy.Append(Group.Actors);
		}

		if (UEditorActorSubsystem* Actors = GEditor->GetEditorSubsystem<UEditorActorSubsystem>())
		{
			Actors->DestroyActors(ToDestroy);
		}
		World->MarkPackageDirty();
	}

	Report->SetNumberField(TEXT("eligible_actors"), Eligible);
	Report->SetNumberField(TEXT("instanced_actors"), Instanced);
	Report->SetNumberField(TEXT("groups"), Groups.Num());
	Report->SetNumberField(TEXT("cells"), Cells.Num());
	Report->SetNumberField(TEXT("created_actors"), CreatedActors);
	Report->SetNumberField(TEXT("created_components"), CreatedComponents);
	Report->SetNumberField(TEXT("nanite_ism_components"), NaniteComponents);
	Report->SetNumberField(TEXT("fallback_hism_components"), FallbackComponents);
	Report->SetNumberField(TEXT("min_copies"), Options.MinCopies);
	Report->SetNumberField(TEXT("cell_size"), Options.CellSize);
	Report->SetArrayField(TEXT("meshes"), MeshReport);
	TSharedRef<FJsonObject> SkippedJson = MakeShared<FJsonObject>();
	for (const TPair<FString, int32>& S : Skipped)
	{
		SkippedJson->SetNumberField(S.Key, S.Value);
	}
	Report->SetObjectField(TEXT("skipped"), SkippedJson);
	TArray<TSharedPtr<FJsonValue>> PropNames;
	for (FProperty* Prop : Props)
	{
		PropNames.Add(MakeShared<FJsonValueString>(Prop->GetName()));
	}
	Report->SetArrayField(TEXT("copied_properties"), PropNames);
	return CoDevKit::JsonToString(Report);
}

#undef LOCTEXT_NAMESPACE
