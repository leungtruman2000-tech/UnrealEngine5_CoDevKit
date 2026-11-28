#include "CoDevKitToolset.h"
#include "Modules/ModuleManager.h"
#include "ToolsetRegistry/UToolsetRegistry.h"

class FCoDevKitMCPModule : public IModuleInterface
{
public:
	virtual void StartupModule() override
	{
		UToolsetRegistry::RegisterToolsetClass(UCoDevKitToolset::StaticClass());
	}

	virtual void ShutdownModule() override
	{
		UToolsetRegistry::UnregisterToolsetClass(UCoDevKitToolset::StaticClass());
	}
};

IMPLEMENT_MODULE(FCoDevKitMCPModule, CoDevKitMCP);
