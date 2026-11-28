#include "CoDevKitValidator.h"

#include "CoDevKitPython.h"
#include "Dom/JsonObject.h"
#include "Dom/JsonValue.h"
#include "Engine/StaticMesh.h"
#include "Engine/Texture2D.h"
#include "IPythonScriptPlugin.h"
#include "Materials/MaterialInterface.h"
#include "Misc/Base64.h"
#include "Misc/DataValidation.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"

#define LOCTEXT_NAMESPACE "CoDevKitValidator"

UCoDevKitValidator::UCoDevKitValidator()
{
	bIsEnabled = true;
}

bool UCoDevKitValidator::CanValidateAsset_Implementation(const FAssetData& InAssetData, UObject* InAsset, FDataValidationContext& InContext) const
{
	if (!InAsset || !(InAsset->IsA<UTexture2D>() || InAsset->IsA<UStaticMesh>() || InAsset->IsA<UMaterialInterface>()))
	{
		return false;
	}
	// Engine and plugin content is out of scope; the Python side applies the budget's exact content roots.
	if (!InAsset->GetPathName().StartsWith(TEXT("/Game/")))
	{
		return false;
	}
	IPythonScriptPlugin* Python = IPythonScriptPlugin::Get();
	return Python && Python->IsPythonAvailable();
}

EDataValidationResult UCoDevKitValidator::ValidateLoadedAsset_Implementation(const FAssetData& InAssetData, UObject* InAsset, FDataValidationContext& InContext)
{
	IPythonScriptPlugin* Python = IPythonScriptPlugin::Get();
	if (!Python || !Python->IsPythonInitialized())
	{
		AssetPasses(InAsset);
		return EDataValidationResult::Valid;
	}

	FString Json, Error;
	if (!CoDevKitPython::EvalJson(TEXT("__import__('codevkit').validate.asset_b64(") + CoDevKitPython::Quote(InAsset->GetPathName()) + TEXT(")"), Json, Error))
	{
		AssetWarning(InAsset, FText::Format(LOCTEXT("PythonFailed", "[CoDevKit] validation could not run: {0}"), FText::FromString(Error.Left(400))));
		return EDataValidationResult::Valid;
	}

	TArray<TSharedPtr<FJsonValue>> Findings;
	TSharedRef<TJsonReader<>> Reader = TJsonReaderFactory<>::Create(Json);
	if (!FJsonSerializer::Deserialize(Reader, Findings))
	{
		AssetWarning(InAsset, LOCTEXT("BadResult", "[CoDevKit] validation returned an unreadable result"));
		return EDataValidationResult::Valid;
	}

	bool bFailed = false;
	for (const TSharedPtr<FJsonValue>& Value : Findings)
	{
		const TSharedPtr<FJsonObject>* Obj = nullptr;
		if (!Value->TryGetObject(Obj))
		{
			continue;
		}
		const FString Severity = (*Obj)->GetStringField(TEXT("severity"));
		const FText Message = FText::FromString((*Obj)->GetStringField(TEXT("message")));
		if (Severity == TEXT("error"))
		{
			AssetFails(InAsset, Message);
			bFailed = true;
		}
		else if (Severity == TEXT("warning"))
		{
			AssetWarning(InAsset, Message);
		}
	}
	if (!bFailed)
	{
		AssetPasses(InAsset);
	}
	return bFailed ? EDataValidationResult::Invalid : EDataValidationResult::Valid;
}

#undef LOCTEXT_NAMESPACE
