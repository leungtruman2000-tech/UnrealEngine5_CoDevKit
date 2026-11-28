using UnrealBuildTool;

// Registers the CoDevKit toolset with the ToolsetRegistry so Unreal's MCP server exposes it to agents.
public class CoDevKitMCP : ModuleRules
{
	public CoDevKitMCP(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine" });

		PrivateDependencyModuleNames.AddRange(new string[]
		{
			"UnrealEd",
			"Json",
			"ToolsetRegistry",
			"PythonScriptPlugin",
			"CoDevKitEditor",
		});
	}
}
