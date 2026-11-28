#include "CoDevKitEditorLibrary.h"

#include "CoDevKitFrameStats.h"
#include "Containers/Ticker.h"
#include "Dom/JsonObject.h"
#include "Dom/JsonValue.h"
#include "Editor/EditorPerformanceSettings.h"
#include "Materials/Material.h"
#include "Materials/MaterialExpressionCustom.h"
#include "Materials/MaterialExpressionMaterialFunctionCall.h"
#include "Materials/MaterialExpressionTextureBase.h"
#include "Materials/MaterialParameterCollection.h"
#include "Misc/CommandLine.h"
#include "UObject/UObjectGlobals.h"

namespace CoDevKit::EditorCapture
{
	enum class EState : uint8 { Idle, Warmup, Running, Done };

	static EState State = EState::Idle;
	static int32 TargetFrames = 0;
	static int32 WarmupRemaining = 0;
	static TArray<FFrameSample> Samples;
	static FTSTicker::FDelegateHandle TickerHandle;

	static const TCHAR* ToString(EState InState)
	{
		switch (InState)
		{
		case EState::Warmup: return TEXT("warmup");
		case EState::Running: return TEXT("running");
		case EState::Done: return TEXT("done");
		default: return TEXT("idle");
		}
	}

	static bool Tick(float DeltaTime)
	{
		if (State == EState::Warmup)
		{
			if (--WarmupRemaining <= 0)
			{
				State = EState::Running;
			}
			return true;
		}
		if (State != EState::Running)
		{
			return false;
		}

		Samples.Add(FFrameSample::Capture(DeltaTime));
		if (Samples.Num() >= TargetFrames)
		{
			State = EState::Done;
			TickerHandle.Reset();
			return false;
		}
		return true;
	}
}

void UCoDevKitEditorLibrary::StartFrameCapture(int32 NumFrames, int32 WarmupFrames)
{
	using namespace CoDevKit::EditorCapture;
	if (TickerHandle.IsValid())
	{
		FTSTicker::GetCoreTicker().RemoveTicker(TickerHandle);
		TickerHandle.Reset();
	}
	Samples.Reset();
	TargetFrames = FMath::Max(1, NumFrames);
	WarmupRemaining = FMath::Max(0, WarmupFrames);
	State = WarmupRemaining > 0 ? EState::Warmup : EState::Running;
	TickerHandle = FTSTicker::GetCoreTicker().AddTicker(FTickerDelegate::CreateStatic(&Tick));
}

FString UCoDevKitEditorLibrary::GetFrameCaptureStatus()
{
	return CoDevKit::EditorCapture::ToString(CoDevKit::EditorCapture::State);
}

FString UCoDevKitEditorLibrary::GetFrameCaptureJson()
{
	using namespace CoDevKit::EditorCapture;
	TSharedRef<FJsonObject> Result = Samples.Num() > 0 ? CoDevKit::SummariseSamples(Samples) : MakeShared<FJsonObject>();
	Result->SetStringField(TEXT("status"), ToString(State));
	Result->SetNumberField(TEXT("frames"), Samples.Num());
	Result->SetNumberField(TEXT("target"), TargetFrames);
	return CoDevKit::JsonToString(Result);
}

void UCoDevKitEditorLibrary::SetBackgroundThrottle(bool bEnabled)
{
	UEditorPerformanceSettings* Settings = GetMutableDefault<UEditorPerformanceSettings>();
	Settings->bThrottleCPUWhenNotForeground = bEnabled;
	Settings->SaveConfig();
}

bool UCoDevKitEditorLibrary::GetBackgroundThrottle()
{
	return GetDefault<UEditorPerformanceSettings>()->bThrottleCPUWhenNotForeground;
}

bool UCoDevKitEditorLibrary::IsInteractiveEditor()
{
	return GIsEditor && !IsRunningCommandlet();
}

FString UCoDevKitEditorLibrary::DescribeMaterial(UMaterial* Material)
{
	TSharedRef<FJsonObject> Out = MakeShared<FJsonObject>();
	if (!Material)
	{
		Out->SetStringField(TEXT("error"), TEXT("null material"));
		return CoDevKit::JsonToString(Out);
	}

	Out->SetStringField(TEXT("path"), Material->GetPathName());
	Out->SetStringField(TEXT("domain"), StaticEnum<EMaterialDomain>()->GetNameStringByValue(Material->MaterialDomain));
	Out->SetStringField(TEXT("blend_mode"), StaticEnum<EBlendMode>()->GetNameStringByValue(Material->BlendMode));
	Out->SetBoolField(TEXT("two_sided"), Material->IsTwoSided());
	Out->SetBoolField(TEXT("used_with_nanite"), Material->GetUsageByFlag(MATUSAGE_Nanite));

	// Shading models
	TArray<TSharedPtr<FJsonValue>> ShadingModels;
	const FMaterialShadingModelField Models = Material->GetShadingModels();
	const UEnum* ShadingEnum = StaticEnum<EMaterialShadingModel>();
	for (int32 Index = 0; Index < (int32)MSM_NUM; ++Index)
	{
		if (Models.HasShadingModel((EMaterialShadingModel)Index))
		{
			ShadingModels.Add(MakeShared<FJsonValueString>(ShadingEnum->GetNameStringByValue(Index)));
		}
	}
	Out->SetArrayField(TEXT("shading_models"), ShadingModels);

	// Connected material inputs (WPO, displacement, PDO, ... matter for Nanite and cost)
	TArray<TSharedPtr<FJsonValue>> Connected;
	const UEnum* PropertyEnum = StaticEnum<EMaterialProperty>();
	for (int32 Index = 0; Index < (int32)MP_MAX; ++Index)
	{
		const EMaterialProperty Property = (EMaterialProperty)Index;
		if (FExpressionInput* Input = Material->GetExpressionInputForProperty(Property))
		{
			if (Input->IsConnected())
			{
				Connected.Add(MakeShared<FJsonValueString>(PropertyEnum->GetNameStringByValue(Index)));
			}
		}
	}
	Out->SetArrayField(TEXT("connected_inputs"), Connected);

	// Expression counts (a shader-compile-free proxy for graph complexity)
	int32 Total = 0, TextureSamples = 0, Custom = 0, FunctionCalls = 0;
	TMap<FString, int32> ByClass;
	for (UMaterialExpression* Expression : Material->GetExpressions())
	{
		if (!Expression)
		{
			continue;
		}
		++Total;
		ByClass.FindOrAdd(Expression->GetClass()->GetName())++;
		if (Expression->IsA<UMaterialExpressionTextureBase>()) { ++TextureSamples; }
		if (Expression->IsA<UMaterialExpressionCustom>()) { ++Custom; }
		if (Expression->IsA<UMaterialExpressionMaterialFunctionCall>()) { ++FunctionCalls; }
	}
	TSharedRef<FJsonObject> Expressions = MakeShared<FJsonObject>();
	Expressions->SetNumberField(TEXT("total"), Total);
	Expressions->SetNumberField(TEXT("texture_samples"), TextureSamples);
	Expressions->SetNumberField(TEXT("custom"), Custom);
	Expressions->SetNumberField(TEXT("function_calls"), FunctionCalls);
	TSharedRef<FJsonObject> ByClassJson = MakeShared<FJsonObject>();
	for (const TPair<FString, int32>& Pair : ByClass)
	{
		ByClassJson->SetNumberField(Pair.Key, Pair.Value);
	}
	Expressions->SetObjectField(TEXT("by_class"), ByClassJson);
	Out->SetObjectField(TEXT("expressions"), Expressions);

	return CoDevKit::JsonToString(Out);
}

bool UCoDevKitEditorLibrary::EnsureCollectionScalarParameter(UMaterialParameterCollection* Collection, FName Name, float DefaultValue)
{
	if (!Collection || Name.IsNone())
	{
		return false;
	}
	for (const FCollectionScalarParameter& P : Collection->ScalarParameters)
	{
		if (P.ParameterName == Name)
		{
			return false;
		}
	}
	Collection->Modify();
	FCollectionScalarParameter P; // constructor assigns a new GUID
	P.ParameterName = Name;
	P.DefaultValue = DefaultValue;
	Collection->ScalarParameters.Add(P);
	FPropertyChangedEvent Event(UMaterialParameterCollection::StaticClass()->FindPropertyByName(TEXT("ScalarParameters")));
	Collection->PostEditChangeProperty(Event);
	Collection->MarkPackageDirty();
	return true;
}

TArray<FString> UCoDevKitEditorLibrary::DescribeCollection(UMaterialParameterCollection* Collection)
{
	TArray<FString> Out;
	if (Collection)
	{
		for (const FCollectionScalarParameter& P : Collection->ScalarParameters)
		{
			Out.Add(FString::Printf(TEXT("%s|%s"), *P.ParameterName.ToString(), *P.Id.ToString()));
		}
	}
	return Out;
}

void UCoDevKitEditorLibrary::ClearPackageDirtyFlag(UObject* Object)
{
	if (Object)
	{
		if (UPackage* Package = Object->GetOutermost())
		{
			Package->SetDirtyFlag(false);
		}
	}
}

bool UCoDevKitEditorLibrary::EnsureCollectionVectorParameter(UMaterialParameterCollection* Collection, FName Name, FLinearColor DefaultValue)
{
	if (!Collection || Name.IsNone())
	{
		return false;
	}
	for (const FCollectionVectorParameter& P : Collection->VectorParameters)
	{
		if (P.ParameterName == Name)
		{
			return false;
		}
	}
	Collection->Modify();
	FCollectionVectorParameter P; // constructor assigns a new GUID
	P.ParameterName = Name;
	P.DefaultValue = DefaultValue;
	Collection->VectorParameters.Add(P);
	FPropertyChangedEvent Event(UMaterialParameterCollection::StaticClass()->FindPropertyByName(TEXT("VectorParameters")));
	Collection->PostEditChangeProperty(Event);
	Collection->MarkPackageDirty();
	return true;
}
