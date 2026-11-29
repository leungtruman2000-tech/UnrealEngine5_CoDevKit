using UnrealBuildTool;

// Editor module: Blueprint/Python-callable editor utilities shared by the artist UI,
// the Python package (Content/Python/codevkit) and the optional MCP bridge plugin.
public class CoDevKitEditor : ModuleRules
{
	public CoDevKitEditor(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine", "CoDevKit" });

		PrivateDependencyModuleNames.AddRange(new string[] { "UnrealEd", "Json", "PythonScriptPlugin", "Slate", "SlateCore", "ToolMenus", "ContentBrowser", "AssetRegistry", "InputCore", "PropertyEditor", "Foliage", "RHI" });
		PublicDependencyModuleNames.Add("DataValidation");
	}
}
