#include "Modules/ModuleManager.h"

#include "Framework/Docking/TabManager.h"
#include "SCoDevKitPanel.h"
#include "Styling/AppStyle.h"
#include "ToolMenus.h"
#include "Widgets/Docking/SDockTab.h"

#define LOCTEXT_NAMESPACE "CoDevKitEditor"

static const FName CoDevKitTabName("CoDevKit");
static const FName CoDevKitRetrofitTabName("CoDevKitRetrofit");

/** Registers the CoDevKit artist panel (Tools > CoDevKit) in interactive editor sessions. */
class FCoDevKitEditorModule : public IModuleInterface
{
public:
	virtual void StartupModule() override
	{
		if (!FSlateApplication::IsInitialized())
		{
			return; // commandlets / -nullrhi: no UI
		}
		FGlobalTabmanager::Get()->RegisterNomadTabSpawner(CoDevKitTabName, FOnSpawnTab::CreateLambda([](const FSpawnTabArgs&)
		{
			return SNew(SDockTab).TabRole(ETabRole::NomadTab)[SNew(SCoDevKitPanel)];
		}))
		.SetDisplayName(LOCTEXT("TabTitle", "CoDevKit Audit & Fix"))
		.SetTooltipText(LOCTEXT("TabTip", "Audit the open level, validate assets and apply fixes against the project budget."))
		.SetIcon(FSlateIcon(FAppStyle::GetAppStyleSetName(), "LevelEditor.Tabs.StatsViewer"));

		FGlobalTabmanager::Get()->RegisterNomadTabSpawner(CoDevKitRetrofitTabName, FOnSpawnTab::CreateLambda([](const FSpawnTabArgs&)
		{
			return SNew(SDockTab).TabRole(ETabRole::NomadTab)[SNew(SCoDevKitPanel).RetrofitMode(true)];
		}))
		.SetDisplayName(LOCTEXT("RetrofitTabTitle", "CoDevKit Retrofit"))
		.SetTooltipText(LOCTEXT("RetrofitTabTip", "Add weather and age to the master materials this level uses, and place the Weather Controller."))
		.SetIcon(FSlateIcon(FAppStyle::GetAppStyleSetName(), "LevelEditor.Tabs.Details"));

		UToolMenus::RegisterStartupCallback(FSimpleMulticastDelegate::FDelegate::CreateLambda([]
		{
			UToolMenu* Menu = UToolMenus::Get()->ExtendMenu("LevelEditor.MainMenu.Tools");
			FToolMenuSection& Section = Menu->FindOrAddSection("CoDevKit", LOCTEXT("Section", "CoDevKit"));
			Section.AddMenuEntry("OpenCoDevKit", LOCTEXT("Open", "CoDevKit Audit & Fix"),
				LOCTEXT("OpenTip", "Audit the open level, validate assets and apply fixes against the project budget."),
				FSlateIcon(FAppStyle::GetAppStyleSetName(), "LevelEditor.Tabs.StatsViewer"),
				FUIAction(FExecuteAction::CreateLambda([] { FGlobalTabmanager::Get()->TryInvokeTab(CoDevKitTabName); })));
			Section.AddMenuEntry("OpenCoDevKitRetrofit", LOCTEXT("OpenRetrofit", "CoDevKit Retrofit"),
				LOCTEXT("OpenRetrofitTip", "Add weather and age to the master materials this level uses."),
				FSlateIcon(FAppStyle::GetAppStyleSetName(), "LevelEditor.Tabs.Details"),
				FUIAction(FExecuteAction::CreateLambda([] { FGlobalTabmanager::Get()->TryInvokeTab(CoDevKitRetrofitTabName); })));
		}));
	}

	virtual void ShutdownModule() override
	{
		if (FSlateApplication::IsInitialized())
		{
			FGlobalTabmanager::Get()->UnregisterNomadTabSpawner(CoDevKitTabName);
			FGlobalTabmanager::Get()->UnregisterNomadTabSpawner(CoDevKitRetrofitTabName);
		}
		if (UObjectInitialized())
		{
			UToolMenus::UnregisterOwner(this);
		}
	}
};

IMPLEMENT_MODULE(FCoDevKitEditorModule, CoDevKitEditor);

#undef LOCTEXT_NAMESPACE
