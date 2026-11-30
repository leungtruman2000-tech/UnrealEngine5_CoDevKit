#pragma once

#include "CoreMinimal.h"
#include "Widgets/SCompoundWidget.h"
#include "Widgets/Views/SListView.h"

/** One finding row shown in the panel. */
struct FCoDevKitPanelRow
{
	FString Severity, Rule, Name, Path, Detail, Title, Why, Fix, AutoFix;
};

/**
 * CoDevKit artist panel (Tools > CoDevKit): audit the open level or validate the assets selected in the Content
 * Browser against the project budget. Rows show severity, rule, asset and detail; selecting one shows why it matters
 * and how to fix it; double-clicking jumps to the asset.
 */
class SCoDevKitPanel : public SCompoundWidget
{
public:
	SLATE_BEGIN_ARGS(SCoDevKitPanel) : _RetrofitMode(false) {}
		/** false = Audit & Fix tab, true = Retrofit tab. */
		SLATE_ARGUMENT(bool, RetrofitMode)
	SLATE_END_ARGS()

	void Construct(const FArguments& InArgs);

	/**
	 * Console command `codev.panel` (automation, demos, docs screenshots):
	 *   audit | retrofit                 open the tab and run Audit open level / retrofit Preview
	 *   select <row> [audit|retrofit]    select a finding row (shows why / fix)
	 *   size <w> <h> [audit|retrofit]    resize the tab's floating window
	 *   shot <audit|retrofit> <png>      save the tab's content as drawn by Slate
	 */
	static void ConsoleCommand(const TArray<FString>& Args);

private:
	static TWeakPtr<SCoDevKitPanel> LastAudit, LastRetrofit;
	using FRowPtr = TSharedPtr<FCoDevKitPanelRow>;

	FReply OnAuditLevel();
	FReply OnValidateSelected();
	FReply OnOpenReport();
	FReply OnPreviewFix();
	FReply OnApplyFix();
	FReply OnUndoFix();
	FReply OnRetrofitPreview();
	FReply OnRetrofitApply(bool bRemove);
	FReply OnAddController();
	void Run(const FString& Expression);
	FText FixLabel() const;

	TSharedRef<ITableRow> OnGenerateRow(FRowPtr Item, const TSharedRef<STableViewBase>& Owner);
	void OnSelectionChanged(FRowPtr Item, ESelectInfo::Type);
	void OnDoubleClick(FRowPtr Item);

	TArray<FRowPtr> Rows;
	TSharedPtr<SListView<FRowPtr>> List;
	FText Summary;
	FText Details;
	FString ReportPath;
	FString SelectedFix;   // automatic fix of the selected finding (kept while previewing its plan)
	bool bCanUndo = false;
	bool bRowSelected = false;
	bool bRetrofitMode = false;

	// Retrofit tab: the level's Weather Controller settings, shown in place (no need to find the actor).
	TSharedPtr<class IDetailsView> ControllerDetails;
	TWeakObjectPtr<AActor> ShownController;
	EActiveTimerReturnType RefreshController(double, float);
	TSharedRef<SWidget> BuildControllerArea();
	TArray<TSharedPtr<FString>> RetrofitFeatures;   // "weather", "age"
	TSharedPtr<FString> SelectedRetrofit;
	FString UndoLabel;
};
