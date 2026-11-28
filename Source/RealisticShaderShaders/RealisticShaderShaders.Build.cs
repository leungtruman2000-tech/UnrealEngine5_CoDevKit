using UnrealBuildTool;

// Tiny module whose only job is to map <Project>/Shaders to the virtual path
// "/RealisticShader" so material Custom nodes can #include our .ush/.usf files.
// It must load at PostConfigInit (set in the .uproject), before shaders compile.
public class RealisticShaderShaders : ModuleRules
{
	public RealisticShaderShaders(ReadOnlyTargetRules Target) : base(Target)
	{
		PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;

		PrivateDependencyModuleNames.AddRange(new string[] { "Core", "RenderCore" });
	}
}
