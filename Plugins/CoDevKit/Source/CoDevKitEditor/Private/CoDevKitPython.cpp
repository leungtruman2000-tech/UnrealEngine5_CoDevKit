#include "CoDevKitPython.h"

#include "IPythonScriptPlugin.h"
#include "Misc/Base64.h"

bool CoDevKitPython::EvalJson(const FString& Expression, FString& OutJson, FString& OutError)
{
	IPythonScriptPlugin* Python = IPythonScriptPlugin::Get();
	if (!Python || !Python->IsPythonInitialized())
	{
		OutError = TEXT("Python is not available (enable the Python Editor Script Plugin).");
		return false;
	}
	FPythonCommandEx Command;
	Command.ExecutionMode = EPythonCommandExecutionMode::EvaluateStatement;
	Command.FileExecutionScope = EPythonFileExecutionScope::Public;
	Command.Command = Expression;
	if (!Python->ExecPythonCommandEx(Command))
	{
		OutError = Command.CommandResult.Left(1000);
		return false;
	}
	FString Encoded = Command.CommandResult.TrimStartAndEnd();
	Encoded.RemoveFromStart(TEXT("'"));
	Encoded.RemoveFromEnd(TEXT("'"));
	TArray<uint8> Bytes;
	if (!FBase64::Decode(Encoded, Bytes))
	{
		OutError = TEXT("Unreadable result from Python.");
		return false;
	}
	Bytes.Add(0);
	OutJson = UTF8_TO_TCHAR(reinterpret_cast<const char*>(Bytes.GetData()));
	return true;
}

FString CoDevKitPython::Quote(const FString& Value)
{
	return TEXT("'") + Value.Replace(TEXT("\\"), TEXT("\\\\")).Replace(TEXT("'"), TEXT("\\'")) + TEXT("'");
}
