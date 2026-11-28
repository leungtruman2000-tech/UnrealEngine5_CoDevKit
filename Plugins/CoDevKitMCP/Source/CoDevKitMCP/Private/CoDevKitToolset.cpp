#include "CoDevKitToolset.h"

#include "CoDevKitEditorLibrary.h"
#include "Dom/JsonObject.h"
#include "Editor.h"
#include "IPythonScriptPlugin.h"
#include "Misc/StringOutputDevice.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"

namespace CoDevKit::MCP
{
	static FString ToJson(const TSharedRef<FJsonObject>& Object)
	{
		FString Out;
		TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&Out);
		FJsonSerializer::Serialize(Object, Writer);
		return Out;
	}
}

FString UCoDevKitToolset::ExecConsoleCommand(const FString& Command)
{
	FStringOutputDevice Output;
	Output.SetAutoEmitLineTerminator(true);
	if (GEditor)
	{
		GEditor->Exec(GEditor->GetEditorWorldContext().World(), *Command, Output);
	}
	return Output;
}

FString UCoDevKitToolset::RunPython(const FString& Code)
{
	TSharedRef<FJsonObject> Result = MakeShared<FJsonObject>();

	IPythonScriptPlugin* Python = IPythonScriptPlugin::Get();
	if (!Python || !Python->IsPythonInitialized())
	{
		Result->SetBoolField(TEXT("success"), false);
		Result->SetStringField(TEXT("output"), TEXT("Python is not available or not initialized."));
		return CoDevKit::MCP::ToJson(Result);
	}

	FPythonCommandEx Command;
	Command.Command = Code;
	Command.ExecutionMode = EPythonCommandExecutionMode::ExecuteFile;
	Command.FileExecutionScope = EPythonFileExecutionScope::Public;
	const bool bSuccess = Python->ExecPythonCommandEx(Command);

	FString Output;
	for (const FPythonLogOutputEntry& Entry : Command.LogOutput)
	{
		if (Entry.Type != EPythonLogOutputType::Info)
		{
			Output += FString::Printf(TEXT("[%s] "), LexToString(Entry.Type));
		}
		Output += Entry.Output;
		Output += TEXT("\n");
	}
	if (!bSuccess && !Command.CommandResult.IsEmpty())
	{
		Output += Command.CommandResult;
	}

	Result->SetBoolField(TEXT("success"), bSuccess);
	Result->SetStringField(TEXT("output"), Output);
	return CoDevKit::MCP::ToJson(Result);
}

void UCoDevKitToolset::StartFrameCapture(int32 NumFrames, int32 WarmupFrames)
{
	UCoDevKitEditorLibrary::StartFrameCapture(NumFrames, WarmupFrames);
}

FString UCoDevKitToolset::GetFrameCapture()
{
	return UCoDevKitEditorLibrary::GetFrameCaptureJson();
}

void UCoDevKitToolset::SetBackgroundThrottle(bool bEnabled)
{
	UCoDevKitEditorLibrary::SetBackgroundThrottle(bEnabled);
}
