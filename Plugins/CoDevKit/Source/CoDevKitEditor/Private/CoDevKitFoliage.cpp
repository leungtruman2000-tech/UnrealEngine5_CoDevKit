// Foliage helpers for the audit (describe) and the foliage fix (collision, refresh). Foliage settings are owned by the
// UFoliageType; the instance components only copy them, so CoDevKit reads and changes the type.

#include "CoDevKitEditorLibrary.h"

#include "Components/HierarchicalInstancedStaticMeshComponent.h"
#include "Dom/JsonObject.h"
#include "Engine/CollisionProfile.h"
#include "Dom/JsonValue.h"
#include "Engine/StaticMesh.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "Engine/LevelStreaming.h"
#include "FoliageType.h"
#include "FoliageType_InstancedStaticMesh.h"
#include "InstancedFoliage.h"
#include "InstancedFoliageActor.h"
#include "Materials/Material.h"
#include "Materials/MaterialInterface.h"
#include "MaterialShared.h"
#include "RHIShaderPlatform.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"

FString UCoDevKitEditorLibrary::DescribeFoliage(UWorld* World)
{
	TArray<TSharedPtr<FJsonValue>> Out;
	if (World)
	{
		for (TActorIterator<AInstancedFoliageActor> It(World); It; ++It)
		{
			AInstancedFoliageActor* IFA = *It;
			IFA->ForEachFoliageInfo([&](UFoliageType* Type, FFoliageInfo& Info)
			{
				if (!Type)
				{
					return true;
				}
				TSharedPtr<FJsonObject> J = MakeShared<FJsonObject>();
				J->SetStringField(TEXT("type"), Type->GetPathName());
				J->SetBoolField(TEXT("is_asset"), Type->IsAsset());
				J->SetStringField(TEXT("actor"), IFA->GetActorNameOrLabel());
				J->SetNumberField(TEXT("instances"), Info.Instances.Num());
				J->SetNumberField(TEXT("scale_max"), FMath::Max3(Type->ScaleX.Max, Type->ScaleY.Max, Type->ScaleZ.Max));
				TArray<TSharedPtr<FJsonValue>> Cull;
				Cull.Add(MakeShared<FJsonValueNumber>(Type->CullDistance.Min));
				Cull.Add(MakeShared<FJsonValueNumber>(Type->CullDistance.Max));
				J->SetArrayField(TEXT("cull"), Cull);
				J->SetBoolField(TEXT("cast_shadow"), Type->CastShadow != 0);
				J->SetNumberField(TEXT("wpo_disable_distance"), Type->WorldPositionOffsetDisableDistance);
				J->SetStringField(TEXT("collision_profile"), Type->BodyInstance.GetCollisionProfileName().ToString());
				J->SetNumberField(TEXT("collision_enabled"), (int32)Type->BodyInstance.GetCollisionEnabled());

				TArray<TSharedPtr<FJsonValue>> Mats;
				if (const UFoliageType_InstancedStaticMesh* ISMType = Cast<UFoliageType_InstancedStaticMesh>(Type))
				{
					if (UStaticMesh* Mesh = ISMType->GetStaticMesh())
					{
						J->SetStringField(TEXT("mesh"), Mesh->GetPathName());
						J->SetNumberField(TEXT("bounds_radius"), Mesh->GetBounds().SphereRadius);
						J->SetBoolField(TEXT("nanite"), Mesh->IsNaniteEnabled());
						J->SetNumberField(TEXT("triangles_lod0"), Mesh->GetNumTriangles(0));
						J->SetNumberField(TEXT("lods"), Mesh->GetNumLODs());
						for (int32 i = 0; i < Mesh->GetStaticMaterials().Num(); ++i)
						{
							UMaterialInterface* M = ISMType->OverrideMaterials.IsValidIndex(i) && ISMType->OverrideMaterials[i]
								? ISMType->OverrideMaterials[i].Get() : Mesh->GetMaterial(i);
							Mats.Add(MakeShared<FJsonValueString>(M ? M->GetPathName() : FString()));
						}
					}
				}
				J->SetArrayField(TEXT("materials"), Mats);
				if (UHierarchicalInstancedStaticMeshComponent* Comp = Info.GetComponent())
				{
					J->SetBoolField(TEXT("component_cast_shadow"), Comp->CastShadow != 0);
					J->SetNumberField(TEXT("component_cull_end"), Comp->InstanceEndCullDistance);
				}
				Out.Add(MakeShared<FJsonValueObject>(J));
				return true;
			});
		}
	}
	FString Json;
	TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&Json);
	FJsonSerializer::Serialize(Out, Writer);
	return Json;
}

bool UCoDevKitEditorLibrary::SetFoliageTypeCollision(UObject* FoliageType, FName Profile, int32 CollisionEnabled)
{
	UFoliageType* Type = Cast<UFoliageType>(FoliageType);
	if (!Type)
	{
		return false;
	}
	Type->Modify();
	FProperty* Prop = FindFProperty<FProperty>(UFoliageType::StaticClass(), GET_MEMBER_NAME_CHECKED(UFoliageType, BodyInstance));
	Type->PreEditChange(Prop);
	if (!Profile.IsNone() && Profile != UCollisionProfile::CustomCollisionProfileName)
	{
		Type->BodyInstance.SetCollisionProfileName(Profile);
	}
	else
	{
		Type->BodyInstance.SetCollisionEnabled((ECollisionEnabled::Type)FMath::Clamp(CollisionEnabled, 0, (int32)ECollisionEnabled::QueryAndProbe));
	}
	FPropertyChangedEvent Event(Prop);
	Type->PostEditChangeProperty(Event);
	return true;
}

TArray<FString> UCoDevKitEditorLibrary::GetMaterialCompileErrors(UMaterialInterface* Material)
{
	TArray<FString> Errors;
	UMaterial* Base = Material ? Material->GetMaterial() : nullptr;
	if (!Base)
	{
		Errors.Add(TEXT("no material"));
		return Errors;
	}
	// Needs an editor with a renderer (not -nullrhi): that's where materials own render resources. An instance with
	// static switches compiles its own permutation, so it's checked through its own resource.
	if (Material == Base)
	{
		Base->ForceRecompileForRendering();
	}
	if (FMaterialResource* Resource = const_cast<FMaterialResource*>(Material->GetMaterialResource(GMaxRHIShaderPlatform)))
	{
		Resource->FinishCompilation();
		Errors = Resource->GetCompileErrors();
	}
	else
	{
		Errors.Add(TEXT("no material resource (run in an editor with rendering, not -nullrhi)"));
	}
	return Errors;
}

TArray<FString> UCoDevKitEditorLibrary::GetStreamingLevelPackages(UWorld* World)
{
	TArray<FString> Out;
	if (World)
	{
		for (ULevelStreaming* Streaming : World->GetStreamingLevels())
		{
			if (Streaming)
			{
				Out.Add(Streaming->GetWorldAssetPackageName());
			}
		}
	}
	return Out;
}

int32 UCoDevKitEditorLibrary::RetargetStreamingLevels(UWorld* World, const TArray<FString>& OldPackages, const TArray<FString>& NewPackages)
{
	int32 Count = 0;
	if (!World || OldPackages.Num() != NewPackages.Num())
	{
		return 0;
	}
	for (ULevelStreaming* Streaming : World->GetStreamingLevels())
	{
		const int32 Index = Streaming ? OldPackages.IndexOfByKey(Streaming->GetWorldAssetPackageName()) : INDEX_NONE;
		if (Index != INDEX_NONE)
		{
			Streaming->Modify();
			Streaming->SetWorldAssetByPackageName(FName(*NewPackages[Index]));
			++Count;
		}
	}
	if (Count)
	{
		World->MarkPackageDirty();
	}
	return Count;
}

int32 UCoDevKitEditorLibrary::RefreshFoliageType(UWorld* World, UObject* FoliageType)
{
	UFoliageType* Type = Cast<UFoliageType>(FoliageType);
	int32 Count = 0;
	if (!World || !Type)
	{
		return 0;
	}
	for (TActorIterator<AInstancedFoliageActor> It(World); It; ++It)
	{
		if (It->FindInfo(Type))
		{
			It->NotifyFoliageTypeChanged(Type, false);
			It->Modify();
			++Count;
		}
	}
	return Count;
}
