#include "SCoDevKitPanel.h"

#include "AssetRegistry/AssetRegistryModule.h"
#include "CoDevKitPython.h"
#include "ContentBrowserModule.h"
#include "Dom/JsonObject.h"
#include "Framework/Application/SlateApplication.h"
#include "Framework/Docking/TabManager.h"
#include "HAL/IConsoleManager.h"
#include "ImageUtils.h"
#include "Misc/FileHelper.h"
#include "Widgets/SWindow.h"
#include "Misc/MessageDialog.h"
#include "HAL/PlatformProcess.h"
#include "IContentBrowserSingleton.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "Styling/AppStyle.h"
#include "CoDevKitWeatherController.h"
#include "Editor.h"
#include "EngineUtils.h"
#include "IDetailsView.h"
#include "Modules/ModuleManager.h"
#include "PropertyEditorModule.h"
#include "Widgets/Layout/SSplitter.h"
#include "Widgets/Input/SButton.h"
#include "Widgets/Input/SComboBox.h"
#include "Widgets/Layout/SBorder.h"
#include "Widgets/Layout/SBox.h"
#include "Widgets/Layout/SScrollBox.h"
#include "Widgets/Text/STextBlock.h"
#include "Widgets/Views/STableRow.h"

#define LOCTEXT_NAMESPACE "CoDevKitPanel"

namespace
{
	const FName ColSeverity("Severity"), ColRule("Rule"), ColAsset("Asset"), ColDetail("Detail"), ColFix("Fix");

	FSlateColor SeverityColor(const FString& Severity)
	{
		if (Severity == TEXT("error")) return FSlateColor(FLinearColor(0.85f, 0.25f, 0.2f));
		if (Severity == TEXT("warning")) return FSlateColor(FLinearColor(0.9f, 0.65f, 0.15f));
		return FSlateColor::UseSubduedForeground();
	}

	class SFindingRow : public SMultiColumnTableRow<TSharedPtr<FCoDevKitPanelRow>>
	{
	public:
		SLATE_BEGIN_ARGS(SFindingRow) {}
		SLATE_END_ARGS()

		void Construct(const FArguments&, const TSharedRef<STableViewBase>& Owner, TSharedPtr<FCoDevKitPanelRow> InItem)
		{
			Item = InItem;
			SMultiColumnTableRow::Construct(FSuperRowType::FArguments().Padding(FMargin(2.f, 3.f)), Owner);
		}

		virtual TSharedRef<SWidget> GenerateWidgetForColumn(const FName& Column) override
		{
			FString Text;
			if (Column == ColSeverity) Text = Item->Severity;
			else if (Column == ColRule) Text = Item->Rule;
			else if (Column == ColAsset) Text = Item->Name;
			else if (Column == ColFix) Text = Item->AutoFix.IsEmpty() ? TEXT("manual") : Item->AutoFix;
			else Text = Item->Detail;
			TSharedRef<STextBlock> Block = SNew(STextBlock).Text(FText::FromString(Text)).ToolTipText(FText::FromString(Item->Path));
			if (Column == ColSeverity)
			{
				Block->SetColorAndOpacity(SeverityColor(Item->Severity));
			}
			else if (Column == ColFix)
			{
				Block->SetColorAndOpacity(Item->AutoFix.IsEmpty() ? FSlateColor::UseSubduedForeground()
					: FSlateColor(FLinearColor(0.3f, 0.75f, 0.45f)));
			}
			return Block;
		}

	private:
		TSharedPtr<FCoDevKitPanelRow> Item;
	};
}

TWeakPtr<SCoDevKitPanel> SCoDevKitPanel::LastAudit;
TWeakPtr<SCoDevKitPanel> SCoDevKitPanel::LastRetrofit;

void SCoDevKitPanel::ConsoleCommand(const TArray<FString>& Args)
{
	if (Args.Num() == 0)
	{
		UE_LOG(LogTemp, Display, TEXT("codev.panel audit | retrofit | select <row> [tab] | size <w> <h> [tab] | shot <tab> <png>"));
		return;
	}
	const FString Cmd = Args[0].ToLower();
	auto Tab = [&](int32 Index) { return Args.IsValidIndex(Index) && Args[Index].Equals(TEXT("retrofit"), ESearchCase::IgnoreCase); };
	auto Open = [](bool bRetrofit) -> TSharedPtr<SCoDevKitPanel>
	{
		FGlobalTabmanager::Get()->TryInvokeTab(FTabId(bRetrofit ? FName("CoDevKitRetrofit") : FName("CoDevKit")));
		return (bRetrofit ? LastRetrofit : LastAudit).Pin();
	};
	if (Cmd == TEXT("audit") || Cmd == TEXT("retrofit"))
	{
		if (TSharedPtr<SCoDevKitPanel> P = Open(Cmd == TEXT("retrofit")))
		{
			Cmd == TEXT("retrofit") ? P->OnRetrofitPreview() : P->OnAuditLevel();
		}
	}
	else if (Cmd == TEXT("select") && Args.Num() > 1)
	{
		TSharedPtr<SCoDevKitPanel> P = Open(Tab(2));
		const int32 Row = FCString::Atoi(*Args[1]);
		if (P && P->Rows.IsValidIndex(Row) && P->List)
		{
			P->List->SetSelection(P->Rows[Row]);
			P->List->RequestScrollIntoView(P->Rows[Row]);
		}
	}
	else if (Cmd == TEXT("size") && Args.Num() > 2)
	{
		TSharedPtr<SCoDevKitPanel> P = Open(Tab(3));
		TSharedPtr<SWindow> Window = P ? FSlateApplication::Get().FindWidgetWindow(P.ToSharedRef()) : nullptr;
		if (Window)
		{
			Window->Resize(FVector2D(FCString::Atof(*Args[1]), FCString::Atof(*Args[2])));
		}
	}
	else if (Cmd == TEXT("shot") && Args.Num() > 2)
	{
		TSharedPtr<SCoDevKitPanel> P = Open(Tab(1));
		TArray<FColor> Pixels;
		FIntVector Size;
		if (P && FSlateApplication::Get().TakeScreenshot(P.ToSharedRef(), Pixels, Size) && Size.X > 0)
		{
			for (FColor& C : Pixels) { C.A = 255; }
			TArray64<uint8> Png;
			FImageUtils::PNGCompressImageArray(Size.X, Size.Y, TArrayView64<const FColor>(Pixels.GetData(), Pixels.Num()), Png);
			FFileHelper::SaveArrayToFile(Png, *Args[2]);
			UE_LOG(LogTemp, Display, TEXT("codev.panel: saved %dx%d to %s"), Size.X, Size.Y, *Args[2]);
		}
		else
		{
			UE_LOG(LogTemp, Warning, TEXT("codev.panel: screenshot failed"));
		}
	}
}

static FAutoConsoleCommand GCoDevKitPanelCommand(TEXT("codev.panel"),
	TEXT("CoDevKit panels: audit | retrofit | select <row> [audit|retrofit] | size <w> <h> [audit|retrofit] | shot <audit|retrofit> <png>"),
	FConsoleCommandWithArgsDelegate::CreateStatic(&SCoDevKitPanel::ConsoleCommand));

void SCoDevKitPanel::Construct(const FArguments& InArgs)
{
	RetrofitFeatures = { MakeShared<FString>(TEXT("weather")), MakeShared<FString>(TEXT("age")) };
	SelectedRetrofit = RetrofitFeatures[0];
	bRetrofitMode = InArgs._RetrofitMode;
	(bRetrofitMode ? LastRetrofit : LastAudit) = SharedThis(this);
	Summary = bRetrofitMode
		? LOCTEXT("IntroRetrofit", "Add shared material features to the master materials this level uses. Pick a feature and Preview to see which masters can take it; drive them with the controls below.")
		: LOCTEXT("Intro", "Audit the open level or validate selected assets against the project budget (Config/CoDevKit/Budget.json). Select a finding with an automatic fix to preview and apply it.");
	const EVisibility AuditVis = bRetrofitMode ? EVisibility::Collapsed : EVisibility::Visible;
	const EVisibility RetrofitVis = bRetrofitMode ? EVisibility::Visible : EVisibility::Collapsed;
	TArray<FName> HiddenColumns;
	if (bRetrofitMode)
	{
		HiddenColumns = { ColSeverity, ColRule, ColFix };
	}
	ChildSlot
	[
		SNew(SVerticalBox)
		+ SVerticalBox::Slot().AutoHeight().Padding(8.f)
		[
			SNew(SHorizontalBox).Visibility(AuditVis)
			+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 6, 0)
			[
				SNew(SButton).Text(LOCTEXT("Audit", "Audit open level")).OnClicked(this, &SCoDevKitPanel::OnAuditLevel)
				.ToolTipText(LOCTEXT("AuditTip", "Run every budget rule on the open level and the assets it uses (a few seconds)."))
			]
			+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 6, 0)
			[
				SNew(SButton).Text(LOCTEXT("Validate", "Validate selected assets")).OnClicked(this, &SCoDevKitPanel::OnValidateSelected)
				.ToolTipText(LOCTEXT("ValidateTip", "Check the textures, meshes and materials selected in the Content Browser (same rules as on save)."))
			]
			+ SHorizontalBox::Slot().AutoWidth()
			[
				SNew(SButton).Text(LOCTEXT("Report", "Open report")).OnClicked(this, &SCoDevKitPanel::OnOpenReport)
				.IsEnabled_Lambda([this] { return !ReportPath.IsEmpty(); })
			]
		]
		+ SVerticalBox::Slot().AutoHeight().Padding(8.f, 0.f, 8.f, 8.f)
		[
			SNew(SHorizontalBox).Visibility(AuditVis)
			+ SHorizontalBox::Slot().AutoWidth().VAlign(VAlign_Center).Padding(0, 0, 8, 0)
			[
				SNew(STextBlock).Text_Lambda([this] { return FixLabel(); })
			]
			+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 6, 0)
			[
				SNew(SButton).Text(LOCTEXT("Preview", "Preview fix")).OnClicked(this, &SCoDevKitPanel::OnPreviewFix)
				.IsEnabled_Lambda([this] { return !SelectedFix.IsEmpty(); })
				.ToolTipText(LOCTEXT("PreviewTip", "Dry run: list exactly what the fix would change. Nothing is modified."))
			]
			+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 6, 0)
			[
				SNew(SButton).Text(LOCTEXT("Apply", "Apply fix…")).OnClicked(this, &SCoDevKitPanel::OnApplyFix)
				.IsEnabled_Lambda([this] { return !SelectedFix.IsEmpty(); })
				.ToolTipText(LOCTEXT("ApplyTip", "Apply the fix (after a confirmation), then re-audit. Level fixes write a copy of the level; asset fixes back up every file first."))
			]
			+ SHorizontalBox::Slot().AutoWidth()
			[
				SNew(SButton).Text(LOCTEXT("Undo", "Undo last fix")).OnClicked(this, &SCoDevKitPanel::OnUndoFix)
				.IsEnabled_Lambda([this] { return bCanUndo; })
				.ToolTipText_Lambda([this] { return FText::FromString(UndoLabel.IsEmpty() ? TEXT("Nothing to undo") : UndoLabel); })
			]
		]
		+ SVerticalBox::Slot().AutoHeight().Padding(8.f)
		[
			SNew(SHorizontalBox).Visibility(RetrofitVis)
			+ SHorizontalBox::Slot().AutoWidth().VAlign(VAlign_Center).Padding(0, 0, 8, 0)
			[
				SNew(STextBlock).Text(LOCTEXT("RetrofitLabel", "Feature:"))
			]
			+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 6, 0)
			[
				SNew(SComboBox<TSharedPtr<FString>>)
				.OptionsSource(&RetrofitFeatures)
				.InitiallySelectedItem(SelectedRetrofit)
				.OnGenerateWidget_Lambda([](TSharedPtr<FString> Item) { return SNew(STextBlock).Text(FText::FromString(*Item)); })
				.OnSelectionChanged_Lambda([this](TSharedPtr<FString> Item, ESelectInfo::Type) { if (Item.IsValid()) { SelectedRetrofit = Item; } })
				.ToolTipText(LOCTEXT("RetrofitPickTip", "Feature to add to the master materials this level uses: weather (wet, puddles, snow, ripples, rain mask) or age (sun fade, grime, streaks, moss, rust, dust, ash)."))
				[
					SNew(STextBlock).Text_Lambda([this] { return FText::FromString(SelectedRetrofit.IsValid() ? *SelectedRetrofit : FString()); })
				]
			]
			+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 6, 0)
			[
				SNew(SButton).Text(LOCTEXT("RfPreview", "Preview")).OnClicked(this, &SCoDevKitPanel::OnRetrofitPreview)
				.ToolTipText(LOCTEXT("RfPreviewTip", "List the masters this level uses and whether each can take the feature. Nothing is modified."))
			]
			+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 6, 0)
			[
				SNew(SButton).Text(LOCTEXT("RfApply", "Apply…")).OnClicked_Lambda([this] { return OnRetrofitApply(false); })
				.ToolTipText(LOCTEXT("RfApplyTip", "Add the feature to every eligible master (files backed up first; Undo last fix removes it)."))
			]
			+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 12, 0)
			[
				SNew(SButton).Text(LOCTEXT("RfRemove", "Remove…")).OnClicked_Lambda([this] { return OnRetrofitApply(true); })
				.ToolTipText(LOCTEXT("RfRemoveTip", "Take the feature out of the masters again (other features stay)."))
			]
			+ SHorizontalBox::Slot().AutoWidth().Padding(0, 0, 6, 0)
			[
				SNew(SButton).Text(LOCTEXT("RfController", "Add Weather Controller")).OnClicked(this, &SCoDevKitPanel::OnAddController)
				.ToolTipText(LOCTEXT("RfControllerTip", "Place (or select) the controller whose sliders drive weather and age in this level."))
			]
			+ SHorizontalBox::Slot().AutoWidth()
			[
				SNew(SButton).Text(LOCTEXT("RfUndo", "Undo last change")).OnClicked(this, &SCoDevKitPanel::OnUndoFix)
				.IsEnabled_Lambda([this] { return bCanUndo; })
				.ToolTipText_Lambda([this] { return FText::FromString(UndoLabel.IsEmpty() ? TEXT("Nothing to undo") : UndoLabel); })
			]
		]
		+ SVerticalBox::Slot().AutoHeight().Padding(8.f, 0.f, 8.f, 6.f)
		[
			SNew(STextBlock).Text_Lambda([this] { return Summary; }).AutoWrapText(true)
		]
		+ SVerticalBox::Slot().FillHeight(1.f).Padding(8.f, 0.f)
		[
			SAssignNew(List, SListView<FRowPtr>)
			.ListItemsSource(&Rows)
			.OnGenerateRow(this, &SCoDevKitPanel::OnGenerateRow)
			.OnSelectionChanged(this, &SCoDevKitPanel::OnSelectionChanged)
			.OnMouseButtonDoubleClick(this, &SCoDevKitPanel::OnDoubleClick)
			.SelectionMode(ESelectionMode::Single)
			.HeaderRow
			(
				SNew(SHeaderRow)
				.HiddenColumnsList(HiddenColumns)
				+ SHeaderRow::Column(ColSeverity).DefaultLabel(LOCTEXT("ColSeverity", "Severity")).FillWidth(0.09f)
				+ SHeaderRow::Column(ColRule).DefaultLabel(LOCTEXT("ColRule", "Rule")).FillWidth(0.24f)
				+ SHeaderRow::Column(ColAsset).DefaultLabel(bRetrofitMode ? LOCTEXT("ColMaster", "Master material") : LOCTEXT("ColAsset", "Asset")).FillWidth(0.22f)
				+ SHeaderRow::Column(ColDetail).DefaultLabel(bRetrofitMode ? LOCTEXT("ColStatus", "Status") : LOCTEXT("ColDetail", "Detail")).FillWidth(0.31f)
				+ SHeaderRow::Column(ColFix).DefaultLabel(LOCTEXT("ColFix", "Automatic fix")).FillWidth(0.14f)
			)
		]
		+ SVerticalBox::Slot().AutoHeight().Padding(8.f)
		[
			SNew(SBorder).BorderImage(FAppStyle::GetBrush("ToolPanel.GroupBorder")).Padding(8.f)
			[
				SNew(SBox).MinDesiredHeight(bRetrofitMode ? 40.f : 70.f)
				[
					SNew(STextBlock).Text_Lambda([this] { return Details; }).AutoWrapText(true)
				]
			]
		]
		+ SVerticalBox::Slot().FillHeight(2.5f).Padding(8.f, 0.f, 8.f, 8.f)
		[
			SNew(SBox).Visibility(RetrofitVis)
			[
				bRetrofitMode ? BuildControllerArea() : SNullWidget::NullWidget
			]
		]
	];
	if (bRetrofitMode)
	{
		// Find the level's controller now and whenever the level changes or the controller is added / deleted.
		RefreshController(0.0, 0.f);
		RegisterActiveTimer(1.f, FWidgetActiveTimerDelegate::CreateSP(this, &SCoDevKitPanel::RefreshController));
	}
}

TSharedRef<SWidget> SCoDevKitPanel::BuildControllerArea()
{
	FPropertyEditorModule& PropertyEditor = FModuleManager::LoadModuleChecked<FPropertyEditorModule>("PropertyEditor");
	FDetailsViewArgs Args;
	Args.bHideSelectionTip = true;
	Args.bAllowSearch = true;
	Args.NameAreaSettings = FDetailsViewArgs::HideNameArea;
	Args.bShowOptions = false;
	Args.bShowPropertyMatrixButton = false;
	ControllerDetails = PropertyEditor.CreateDetailView(Args);
	// Only the controller's own settings (Weather, Rain, Rain Mask, Age), not Transform / Rendering / Actor.
	ControllerDetails->SetIsPropertyVisibleDelegate(FIsPropertyVisible::CreateLambda([](const FPropertyAndParent& P)
	{
		const FProperty* Root = P.ParentProperties.Num() > 0 ? P.ParentProperties.Last() : &P.Property;
		const FString Category = Root->GetMetaData(TEXT("Category"));
		return Category.StartsWith(TEXT("Weather")) || Category.StartsWith(TEXT("Age"));
	}));
	return SNew(SVerticalBox)
		+ SVerticalBox::Slot().AutoHeight().Padding(0.f, 0.f, 0.f, 4.f)
		[
			SNew(STextBlock)
			.Font(FAppStyle::GetFontStyle("BoldFont"))
			.Text_Lambda([this]
			{
				return ShownController.IsValid()
					? FText::Format(LOCTEXT("CtlTitle", "Controls — {0} (changes are saved with the level; Ctrl+Z works)"), FText::FromString(ShownController->GetActorLabel()))
					: LOCTEXT("CtlNone", "Controls — this level has no Weather Controller yet: click Add Weather Controller.");
			})
		]
		+ SVerticalBox::Slot().FillHeight(1.f)
		[
			ControllerDetails.ToSharedRef()
		];
}

EActiveTimerReturnType SCoDevKitPanel::RefreshController(double, float)
{
	UWorld* World = GEditor ? GEditor->GetEditorWorldContext().World() : nullptr;
	if (ShownController.IsValid() && ShownController->GetWorld() == World)
	{
		return EActiveTimerReturnType::Continue;
	}
	ACoDevKitWeatherController* Found = nullptr;
	if (World)
	{
		for (TActorIterator<ACoDevKitWeatherController> It(World); It; ++It)
		{
			Found = *It;
			break;
		}
	}
	ShownController = Found;
	if (ControllerDetails.IsValid())
	{
		ControllerDetails->SetObject(Found);
	}
	return EActiveTimerReturnType::Continue;
}

FReply SCoDevKitPanel::OnAuditLevel()
{
	Run(TEXT("__import__('codevkit').panel.audit_open_level()"));
	return FReply::Handled();
}

FReply SCoDevKitPanel::OnValidateSelected()
{
	Run(TEXT("__import__('codevkit').panel.validate_selected()"));
	return FReply::Handled();
}

FText SCoDevKitPanel::FixLabel() const
{
	if (SelectedFix.IsEmpty())
	{
		return bRowSelected
			? LOCTEXT("ManualFix", "No automatic fix for this finding (see Fix below):")
			: LOCTEXT("NoFix", "Select a finding marked with an automatic fix:");
	}
	return FText::Format(LOCTEXT("FixFor", "Automatic fix: {0}"), FText::FromString(SelectedFix));
}

FReply SCoDevKitPanel::OnPreviewFix()
{
	Run(FString::Printf(TEXT("__import__('codevkit').panel.preview_fix(%s)"), *CoDevKitPython::Quote(SelectedFix)));
	return FReply::Handled();
}

FReply SCoDevKitPanel::OnApplyFix()
{
	FString Json, Error;
	FText Title = LOCTEXT("ApplyTitle", "CoDevKit");
	FText Message = FText::Format(LOCTEXT("ApplyDefault", "Apply the automatic fix '{0}'?"), FText::FromString(SelectedFix));
	TArray<FString> Choices;  // option ids when the fix is an art call (first = recommended)
	if (CoDevKitPython::EvalJson(FString::Printf(TEXT("__import__('codevkit').panel.fix_info(%s)"), *CoDevKitPython::Quote(SelectedFix)), Json, Error))
	{
		TSharedPtr<FJsonObject> Info;
		if (FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Json), Info) && Info.IsValid())
		{
			Title = FText::FromString(Info->GetStringField(TEXT("title")));
			Message = FText::FromString(Info->GetStringField(TEXT("text")));
			const TArray<TSharedPtr<FJsonValue>>* ChoiceValues = nullptr;
			if (Info->TryGetArrayField(TEXT("choices"), ChoiceValues))
			{
				for (const TSharedPtr<FJsonValue>& V : *ChoiceValues)
				{
					Choices.Add(V->AsObject()->GetStringField(TEXT("id")));
				}
			}
		}
	}

	FString Option;
	if (Choices.Num() >= 2)
	{
		const EAppReturnType::Type Answer = FMessageDialog::Open(EAppMsgType::YesNoCancel, Message, Title);
		if (Answer == EAppReturnType::Yes) Option = Choices[0];
		else if (Answer == EAppReturnType::No) Option = Choices[1];
		else return FReply::Handled();
	}
	else if (FMessageDialog::Open(EAppMsgType::OkCancel, Message, Title) != EAppReturnType::Ok)
	{
		return FReply::Handled();
	}
	Run(FString::Printf(TEXT("__import__('codevkit').panel.apply_fix(%s%s)"), *CoDevKitPython::Quote(SelectedFix),
		Option.IsEmpty() ? TEXT("") : *(TEXT(", ") + CoDevKitPython::Quote(Option))));
	return FReply::Handled();
}

FReply SCoDevKitPanel::OnUndoFix()
{
	const FText Message = FText::Format(LOCTEXT("UndoConfirm", "{0}\n\nAsset fixes are restored from their backup record; level fixes reopen the original level (the fixed copy is kept)."),
		FText::FromString(UndoLabel));
	if (FMessageDialog::Open(EAppMsgType::OkCancel, Message, LOCTEXT("UndoTitle", "CoDevKit: undo last fix")) == EAppReturnType::Ok)
	{
		Run(TEXT("__import__('codevkit').panel.undo_last()"));
	}
	return FReply::Handled();
}

FReply SCoDevKitPanel::OnRetrofitPreview()
{
	Run(FString::Printf(TEXT("__import__('codevkit').panel.retrofit_preview(%s)"), *CoDevKitPython::Quote(*SelectedRetrofit)));
	return FReply::Handled();
}

FReply SCoDevKitPanel::OnRetrofitApply(bool bRemove)
{
	const FString Feature = *SelectedRetrofit;
	FText Title = LOCTEXT("RfTitle", "CoDevKit retrofit");
	FText Message = FText::FromString(Feature);
	FString Json, Error;
	if (CoDevKitPython::EvalJson(FString::Printf(TEXT("__import__('codevkit').panel.retrofit_info(%s, %s)"),
		*CoDevKitPython::Quote(Feature), *CoDevKitPython::Quote(bRemove ? TEXT("remove") : TEXT("apply"))), Json, Error))
	{
		TSharedPtr<FJsonObject> Info;
		if (FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Json), Info) && Info.IsValid())
		{
			Title = FText::FromString(Info->GetStringField(TEXT("title")));
			Message = FText::FromString(Info->GetStringField(TEXT("text")));
		}
	}
	if (FMessageDialog::Open(EAppMsgType::OkCancel, Message, Title) == EAppReturnType::Ok)
	{
		Run(FString::Printf(TEXT("__import__('codevkit').panel.retrofit_apply(%s, remove=%s)"),
			*CoDevKitPython::Quote(Feature), bRemove ? TEXT("True") : TEXT("False")));
	}
	return FReply::Handled();
}

FReply SCoDevKitPanel::OnAddController()
{
	Run(TEXT("__import__('codevkit').panel.add_weather_controller()"));
	ShownController.Reset();          // pick up the new (or existing) controller immediately
	RefreshController(0.0, 0.f);
	return FReply::Handled();
}

FReply SCoDevKitPanel::OnOpenReport()
{
	if (!ReportPath.IsEmpty())
	{
		FPlatformProcess::LaunchFileInDefaultExternalApplication(*ReportPath);
	}
	return FReply::Handled();
}

void SCoDevKitPanel::Run(const FString& Expression)
{
	Rows.Reset();
	Details = FText::GetEmpty();
	FString Json, Error;
	if (!CoDevKitPython::EvalJson(Expression, Json, Error))
	{
		Summary = FText::FromString(TEXT("CoDevKit could not run: ") + Error);
		List->RequestListRefresh();
		return;
	}
	TSharedPtr<FJsonObject> Root;
	if (!FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Json), Root) || !Root.IsValid())
	{
		Summary = LOCTEXT("BadJson", "CoDevKit returned an unreadable result.");
		List->RequestListRefresh();
		return;
	}
	Summary = FText::FromString(Root->GetStringField(TEXT("summary")));
	ReportPath = Root->GetStringField(TEXT("report"));
	Root->TryGetBoolField(TEXT("can_undo"), bCanUndo);
	Root->TryGetStringField(TEXT("undo_label"), UndoLabel);
	for (const TSharedPtr<FJsonValue>& V : Root->GetArrayField(TEXT("rows")))
	{
		const TSharedPtr<FJsonObject> O = V->AsObject();
		TSharedPtr<FCoDevKitPanelRow> R = MakeShared<FCoDevKitPanelRow>();
		R->Severity = O->GetStringField(TEXT("severity"));
		R->Rule = O->GetStringField(TEXT("rule"));
		R->Name = O->GetStringField(TEXT("name"));
		R->Path = O->GetStringField(TEXT("path"));
		R->Detail = O->GetStringField(TEXT("detail"));
		R->Title = O->GetStringField(TEXT("title"));
		R->Why = O->GetStringField(TEXT("why"));
		R->Fix = O->GetStringField(TEXT("fix"));
		R->AutoFix = O->GetStringField(TEXT("auto_fix"));
		Rows.Add(R);
	}
	List->RequestListRefresh();
}

TSharedRef<ITableRow> SCoDevKitPanel::OnGenerateRow(FRowPtr Item, const TSharedRef<STableViewBase>& Owner)
{
	return SNew(SFindingRow, Owner, Item);
}

void SCoDevKitPanel::OnSelectionChanged(FRowPtr Item, ESelectInfo::Type)
{
	if (!Item.IsValid())
	{
		Details = FText::GetEmpty();
		bRowSelected = false;
		return;
	}
	SelectedFix = Item->AutoFix;  // the fix bar always follows the selected row (preview plan rows carry their fix)
	bRowSelected = true;
	if (bRetrofitMode)
	{
		Details = FText::FromString(FString::Printf(TEXT("%s: %s\n%s\nDouble-click to show the material in the Content Browser."),
			*Item->Name, *Item->Detail, *Item->Why));
		return;
	}
	FString Text = FString::Printf(TEXT("%s\nWhy: %s\nFix: %s"), *Item->Title, *Item->Why, *Item->Fix);
	if (!Item->AutoFix.IsEmpty())
	{
		Text += FString::Printf(TEXT("\nAutomatic fix available: %s — use Preview fix, then Apply fix."), *Item->AutoFix);
	}
	if (!Item->Path.IsEmpty())
	{
		Text += TEXT("\nDouble-click to show the asset in the Content Browser.");
	}
	Details = FText::FromString(Text);
}

void SCoDevKitPanel::OnDoubleClick(FRowPtr Item)
{
	if (!Item.IsValid() || Item->Path.IsEmpty())
	{
		return;
	}
	IAssetRegistry& Registry = FModuleManager::LoadModuleChecked<FAssetRegistryModule>("AssetRegistry").Get();
	FAssetData Data = Registry.GetAssetByObjectPath(FSoftObjectPath(Item->Path));
	if (Data.IsValid())
	{
		FContentBrowserModule& CB = FModuleManager::LoadModuleChecked<FContentBrowserModule>("ContentBrowser");
		CB.Get().SyncBrowserToAssets(TArray<FAssetData>{ Data });
	}
}

#undef LOCTEXT_NAMESPACE
