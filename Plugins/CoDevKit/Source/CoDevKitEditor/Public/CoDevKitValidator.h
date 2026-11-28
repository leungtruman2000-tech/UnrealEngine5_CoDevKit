#pragma once

#include "CoreMinimal.h"
#include "EditorValidatorBase.h"
#include "CoDevKitValidator.generated.h"

/**
 * Runs CoDevKit's budget rules on textures, static meshes and materials through Unreal's Data Validation:
 * when an asset is saved (Project Settings > Data Validation > Validate On Save), from "Validate Assets" in the
 * content browser, on changelist submit, and in the DataValidation commandlet.
 *
 * The rules themselves live in Python (codevkit.validate, sharing the audit's rule functions and the project
 * budget), so a save-time message and an audit finding always agree. Budget errors fail validation; warnings are
 * reported but don't block. Disable per project with  [/Script/CoDevKitEditor.CoDevKitValidator] bIsEnabled=False
 * in DefaultEditor.ini.
 */
UCLASS()
class CODEVKITEDITOR_API UCoDevKitValidator : public UEditorValidatorBase
{
	GENERATED_BODY()

public:
	UCoDevKitValidator();

protected:
	virtual bool CanValidateAsset_Implementation(const FAssetData& InAssetData, UObject* InAsset, FDataValidationContext& InContext) const override;
	virtual EDataValidationResult ValidateLoadedAsset_Implementation(const FAssetData& InAssetData, UObject* InAsset, FDataValidationContext& InContext) override;
};
