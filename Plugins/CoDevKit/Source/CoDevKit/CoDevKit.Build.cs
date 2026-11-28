using UnrealBuildTool;

// Runtime module: things that must work in a standalone -game process (the benchmark runner).
public class CoDevKit : ModuleRules
{
	public CoDevKit(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PublicDependencyModuleNames.AddRange(new string[] { "Core", "CoreUObject", "Engine" });

		PrivateDependencyModuleNames.AddRange(new string[] { "RHI", "RenderCore", "Json" });
	}
}
