// CoDevKit benchmark runner.
//
//   codev.bench [frames=300] [warmup=180] [quit=1] [shots=1] [label=run] [tag=Bench]
//               [csv=1] [views=shadercomplexity+quadoverdraw] [viewframes=30]
//
// For every camera actor tagged "<tag>:<ShotName>" (sorted by ShotName):
//   1. Warmup   — `warmup` frames for streaming, shader compilation, TSR/Lumen history; lit screenshot near the end.
//   2. Sampling — `frames` frames of engine stat counters (frame/game/render/RHI/GPU ms, draw calls, primitives).
//                 The window is marked in the CSV profiler capture with events "CDK_BEGIN:<Shot>" / "CDK_END:<Shot>"
//                 and in Unreal Insights traces with bookmarks, so per-pass GPU timings and memory can be
//                 attributed to the shot afterwards (codevkit.profile).
//   3. Views    — optional debug view modes (e.g. shader complexity, quad overdraw): switch, wait `viewframes`
//                 frames, screenshot, restore lit. Done after sampling so it never affects timings.
// Writes <Project>/Saved/CoDevKit/Bench/<label>_<timestamp>.json (+ .csv, + PNGs).
//
// Designed for a standalone -game process (Scripts/RunBenchmark.ps1); also works in PIE (quit=0).
// Per-pass GPU timings need -csvGpuStats on the command line (the script adds it).

#include "Camera/CameraActor.h"
#include "CoDevKitFrameStats.h"
#include "Containers/Ticker.h"
#include "Dom/JsonObject.h"
#include "Dom/JsonValue.h"
#include "DynamicRHI.h"
#include "Engine/Engine.h"
#include "Engine/GameViewportClient.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "GameFramework/Pawn.h"
#include "GameFramework/PlayerController.h"
#include "HAL/IConsoleManager.h"
#include "HAL/PlatformMisc.h"
#include "Misc/App.h"
#include "Misc/DateTime.h"
#include "Misc/EngineVersion.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "ProfilingDebugging/CsvProfiler.h"
#include "ProfilingDebugging/MiscTrace.h"
#include "RHI.h"
#include "UnrealClient.h"

DEFINE_LOG_CATEGORY_STATIC(LogCoDevKitBench, Log, All);

namespace CoDevKit::Bench
{
	/** Bump when the JSON layout changes, so compare tools can refuse mismatched files. */
	static constexpr int32 SchemaVersion = 2;

	enum class EPhase : uint8 { Warmup, Sampling, Views, Finishing };

	struct FShot
	{
		FString Name;
		TWeakObjectPtr<ACameraActor> Camera;
	};

	struct FRun
	{
		TWeakObjectPtr<UWorld> World;
		TArray<FShot> Shots;
		int32 ShotIndex = 0;
		EPhase Phase = EPhase::Warmup;
		int32 PhaseFrame = 0;
		int32 ViewIndex = 0;

		int32 Frames = 300;
		int32 Warmup = 180;
		int32 ViewFrames = 30;
		bool bQuit = true;
		bool bScreenshots = true;
		bool bCsv = true;
		TArray<FString> Views;
		FString Label = TEXT("run");
		FString Tag = TEXT("Bench");
		FString Stamp;

		TArray<FFrameSample> Samples;
		TSharedPtr<FJsonObject> Results;
		TOptional<TSharedFuture<FString>> CsvFuture;
		FTSTicker::FDelegateHandle Ticker;
	};

	static TUniquePtr<FRun> GRun;

	static FString OutputDir()
	{
		return FPaths::Combine(FPaths::ProjectSavedDir(), TEXT("CoDevKit"), TEXT("Bench"));
	}

	static FString ShotFilePath(const FRun& Run, const FString& ShotName, const FString& Suffix = FString())
	{
		const FString Name = Suffix.IsEmpty() ? ShotName : ShotName + TEXT("_") + Suffix;
		return FPaths::Combine(OutputDir(), FString::Printf(TEXT("%s_%s_%s.png"), *Run.Label, *Run.Stamp, *Name));
	}

	static void Exec(FRun& Run, const TCHAR* Command)
	{
		// Route through the player controller like a typed console command, so viewport-client commands
		// (e.g. `viewmode`) are handled; GEngine->Exec alone doesn't reach UGameViewportClient.
		UWorld* World = Run.World.Get();
		if (APlayerController* PC = World ? World->GetFirstPlayerController() : nullptr)
		{
			const FString Result = PC->ConsoleCommand(Command, /*bWriteToLog*/ true);
			UE_LOGF(LogCoDevKitBench, Display, "%ls -> %ls", Command, *Result.TrimStartAndEnd());
		}
		else if (GEngine && World)
		{
			GEngine->Exec(World, Command);
		}
	}

	/**
	 * Applies a debug view: a plain view-mode name ("shadercomplexity", "quadoverdraw", "lightcomplexity", ...)
	 * or "nanite:<Mode>" for Nanite visualizations ("nanite:Overdraw", "nanite:RasterMode", "nanite:EvaluateWPO",
	 * "nanite:PixelProgrammable", ...). Classic shader complexity/overdraw don't reflect Nanite's real cost.
	 */
	static void ApplyView(FRun& Run, const FString& View)
	{
		FString NaniteMode;
		if (View.Split(TEXT(":"), nullptr, &NaniteMode) && View.StartsWith(TEXT("nanite:"), ESearchCase::IgnoreCase))
		{
			Exec(Run, *(TEXT("r.Nanite.Visualize ") + NaniteMode));
			Exec(Run, TEXT("viewmode VisualizeNanite"));
		}
		else
		{
			Exec(Run, *(TEXT("viewmode ") + View));
		}
	}

	static void RestoreLit(FRun& Run)
	{
		Exec(Run, TEXT("viewmode lit"));
	}

	static FString ViewFileSuffix(const FString& View)
	{
		return View.Replace(TEXT(":"), TEXT("-"));
	}

	static void ViewShot(FRun& Run)
	{
		UWorld* World = Run.World.Get();
		APlayerController* PC = World ? World->GetFirstPlayerController() : nullptr;
		ACameraActor* Camera = Run.Shots[Run.ShotIndex].Camera.Get();
		if (PC && Camera)
		{
			if (APawn* Pawn = PC->GetPawn())
			{
				Pawn->SetActorHiddenInGame(true);
				Pawn->SetActorEnableCollision(false);
			}
			PC->SetViewTargetWithBlend(Camera, 0.f);
			// The `viewmode` command is ignored without a cheat manager (UGameViewportClient::HandleViewModeCommand).
			if (Run.Views.Num() > 0 && !PC->CheatManager)
			{
				PC->AddCheats(/*bForce*/ true);
			}
		}
		UE_LOGF(LogCoDevKitBench, Display, "Shot %d/%d: %ls", Run.ShotIndex + 1, Run.Shots.Num(), *Run.Shots[Run.ShotIndex].Name);
	}

	static int32 GetCVarInt(const TCHAR* Name)
	{
		IConsoleVariable* CVar = IConsoleManager::Get().FindConsoleVariable(Name);
		return CVar ? CVar->GetInt() : -1;
	}

	static TSharedRef<FJsonObject> DescribeEnvironment(UWorld* World)
	{
		TSharedRef<FJsonObject> Env = MakeShared<FJsonObject>();
		Env->SetStringField(TEXT("project"), FApp::GetProjectName());
		Env->SetStringField(TEXT("map"), World->GetMapName());
		Env->SetStringField(TEXT("engine"), FEngineVersion::Current().ToString());
		Env->SetStringField(TEXT("build_config"), LexToString(FApp::GetBuildConfiguration()));
		Env->SetBoolField(TEXT("editor"), GIsEditor);
		Env->SetStringField(TEXT("gpu"), GRHIAdapterName);
		Env->SetStringField(TEXT("rhi"), GDynamicRHI ? GDynamicRHI->GetName() : TEXT("unknown"));
		Env->SetStringField(TEXT("cpu"), FPlatformMisc::GetCPUBrand().TrimStartAndEnd());
		Env->SetNumberField(TEXT("cpu_cores"), FPlatformMisc::NumberOfCores());
		if (GEngine && GEngine->GameViewport && GEngine->GameViewport->Viewport)
		{
			const FIntPoint Size = GEngine->GameViewport->Viewport->GetSizeXY();
			Env->SetStringField(TEXT("resolution"), FString::Printf(TEXT("%dx%d"), Size.X, Size.Y));
		}
		if (IConsoleVariable* SP = IConsoleManager::Get().FindConsoleVariable(TEXT("r.ScreenPercentage")))
		{
			Env->SetNumberField(TEXT("screen_percentage"), SP->GetFloat());
		}
		Env->SetBoolField(TEXT("gpu_csv_stats"), GetCVarInt(TEXT("r.GPUCsvStatsEnabled")) > 0);

		TSharedRef<FJsonObject> Scalability = MakeShared<FJsonObject>();
		for (const TCHAR* Group : { TEXT("sg.ResolutionQuality"), TEXT("sg.ViewDistanceQuality"), TEXT("sg.AntiAliasingQuality"),
				 TEXT("sg.ShadowQuality"), TEXT("sg.GlobalIlluminationQuality"), TEXT("sg.ReflectionQuality"),
				 TEXT("sg.PostProcessQuality"), TEXT("sg.TextureQuality"), TEXT("sg.EffectsQuality"),
				 TEXT("sg.FoliageQuality"), TEXT("sg.ShadingQuality") })
		{
			Scalability->SetNumberField(Group, GetCVarInt(Group));
		}
		Env->SetObjectField(TEXT("scalability"), Scalability);
		return Env;
	}

	static void WriteResults(FRun& Run)
	{
		Run.Results->SetStringField(TEXT("finished"), FDateTime::Now().ToIso8601());
		const FString Path = FPaths::Combine(OutputDir(), FString::Printf(TEXT("%s_%s.json"), *Run.Label, *Run.Stamp));
		FFileHelper::SaveStringToFile(JsonToString(Run.Results.ToSharedRef()), *Path);
		UE_LOGF(LogCoDevKitBench, Display, "Benchmark written: %ls", *FPaths::ConvertRelativePathToFull(Path));
	}

	static bool Tick(float DeltaTime)
	{
		if (!GRun)
		{
			return false;
		}
		FRun& Run = *GRun;
		if (!Run.World.IsValid())
		{
			UE_LOGF(LogCoDevKitBench, Error, "World went away; aborting benchmark.");
			GRun.Reset();
			return false;
		}

		// Valid in every phase except Finishing (which runs after the last shot).
		const FString ShotName = Run.Shots.IsValidIndex(Run.ShotIndex) ? Run.Shots[Run.ShotIndex].Name : FString();
		++Run.PhaseFrame;

		switch (Run.Phase)
		{
		case EPhase::Warmup:
			// Lit screenshot near the end of warmup: the view has settled and the readback hitch lands before sampling.
			if (Run.bScreenshots && Run.PhaseFrame == FMath::Max(1, Run.Warmup - 10))
			{
				FScreenshotRequest::RequestScreenshot(ShotFilePath(Run, ShotName), /*bShowUI*/ false, /*bAddFilenameSuffix*/ false);
			}
			if (Run.PhaseFrame >= Run.Warmup)
			{
				Run.Phase = EPhase::Sampling;
				Run.PhaseFrame = 0;
				CSV_EVENT_GLOBAL(TEXT("CDK_BEGIN:%s"), *ShotName);
				TRACE_BOOKMARK(TEXT("CDK_BEGIN:%s"), *ShotName);
			}
			return true;

		case EPhase::Sampling:
			Run.Samples.Add(FFrameSample::Capture(DeltaTime));
			if (Run.Samples.Num() >= Run.Frames)
			{
				CSV_EVENT_GLOBAL(TEXT("CDK_END:%s"), *ShotName);
				TRACE_BOOKMARK(TEXT("CDK_END:%s"), *ShotName);
				Run.Results->GetObjectField(TEXT("shots"))->SetObjectField(ShotName, SummariseSamples(Run.Samples));
				Run.Samples.Reset();
				Run.Phase = EPhase::Views;
				Run.PhaseFrame = 0;
				Run.ViewIndex = 0;
				if (Run.Views.Num() > 0)
				{
					ApplyView(Run, Run.Views[0]);
				}
			}
			return true;

		case EPhase::Views:
			if (Run.ViewIndex < Run.Views.Num())
			{
				if (Run.PhaseFrame == Run.ViewFrames)
				{
					FScreenshotRequest::RequestScreenshot(ShotFilePath(Run, ShotName, ViewFileSuffix(Run.Views[Run.ViewIndex])), false, false);
				}
				if (Run.PhaseFrame >= Run.ViewFrames + 3)   // let the screenshot resolve before switching
				{
					Run.PhaseFrame = 0;
					RestoreLit(Run);
					if (++Run.ViewIndex < Run.Views.Num())
					{
						ApplyView(Run, Run.Views[Run.ViewIndex]);
					}
				}
				return true;
			}

			// Next shot, or finish.
			Run.PhaseFrame = 0;
			if (++Run.ShotIndex < Run.Shots.Num())
			{
				Run.Phase = EPhase::Warmup;
				ViewShot(Run);
				return true;
			}
			Run.Phase = EPhase::Finishing;
#if CSV_PROFILER
			if (Run.bCsv && FCsvProfiler::Get()->IsCapturing())
			{
				Run.CsvFuture = FCsvProfiler::Get()->EndCapture();
			}
#endif
			return true;

		case EPhase::Finishing:
			// Wait for the CSV file to finish writing (async) before writing results and quitting.
			if (Run.CsvFuture.IsSet())
			{
				if (!Run.CsvFuture->IsReady())
				{
					return true;
				}
				const FString CsvPath = FPaths::ConvertRelativePathToFull(Run.CsvFuture->Get());
				Run.Results->SetStringField(TEXT("csv"), CsvPath);
				UE_LOGF(LogCoDevKitBench, Display, "CSV profile written: %ls", *CsvPath);
			}
			WriteResults(Run);
			{
				const bool bQuit = Run.bQuit;
				Run.Ticker.Reset();
				GRun.Reset();
				if (bQuit)
				{
					FPlatformMisc::RequestExit(false, TEXT("codev.bench finished"));
				}
			}
			return false;
		}
		return true;
	}

	static void Start(const TArray<FString>& Args, UWorld* World)
	{
		if (!World)
		{
			UE_LOGF(LogCoDevKitBench, Error, "codev.bench: no world.");
			return;
		}
		if (GRun)
		{
			UE_LOGF(LogCoDevKitBench, Warning, "codev.bench: a benchmark is already running.");
			return;
		}

		TUniquePtr<FRun> Run = MakeUnique<FRun>();
		Run->World = World;
		for (const FString& Arg : Args)
		{
			FString Key, Value;
			if (!Arg.Split(TEXT("="), &Key, &Value)) { continue; }
			if (Key == TEXT("frames")) { Run->Frames = FMath::Max(1, FCString::Atoi(*Value)); }
			else if (Key == TEXT("warmup")) { Run->Warmup = FMath::Max(1, FCString::Atoi(*Value)); }
			else if (Key == TEXT("viewframes")) { Run->ViewFrames = FMath::Max(1, FCString::Atoi(*Value)); }
			else if (Key == TEXT("quit")) { Run->bQuit = Value != TEXT("0"); }
			else if (Key == TEXT("shots")) { Run->bScreenshots = Value != TEXT("0"); }
			else if (Key == TEXT("csv")) { Run->bCsv = Value != TEXT("0"); }
			else if (Key == TEXT("label")) { Run->Label = Value; }
			else if (Key == TEXT("tag")) { Run->Tag = Value; }
			// '+' separated: -ExecCmds splits its own commands on ','.
			else if (Key == TEXT("views")) { Value.Replace(TEXT(","), TEXT("+")).ParseIntoArray(Run->Views, TEXT("+"), true); }
		}

		const FString Prefix = Run->Tag + TEXT(":");
		for (TActorIterator<ACameraActor> It(World); It; ++It)
		{
			for (const FName& Tag : It->Tags)
			{
				FString TagStr = Tag.ToString();
				if (TagStr.RemoveFromStart(Prefix))
				{
					Run->Shots.Add({ TagStr, *It });
				}
			}
		}
		Run->Shots.Sort([](const FShot& A, const FShot& B) { return A.Name < B.Name; });
		if (Run->Shots.IsEmpty())
		{
			UE_LOGF(LogCoDevKitBench, Error, "codev.bench: no cameras tagged '%ls<Name>' in %ls.", *Prefix, *World->GetMapName());
			if (Run->bQuit)
			{
				FPlatformMisc::RequestExit(false, TEXT("codev.bench found no cameras"));
			}
			return;
		}

		Run->Stamp = FDateTime::Now().ToString(TEXT("%Y%m%d_%H%M%S"));
		Run->Results = MakeShared<FJsonObject>();
		Run->Results->SetNumberField(TEXT("schema"), SchemaVersion);
		Run->Results->SetStringField(TEXT("label"), Run->Label);
		Run->Results->SetStringField(TEXT("started"), FDateTime::Now().ToIso8601());
		Run->Results->SetNumberField(TEXT("frames_per_shot"), Run->Frames);
		Run->Results->SetNumberField(TEXT("warmup_frames"), Run->Warmup);
		TArray<TSharedPtr<FJsonValue>> ViewsJson;
		for (const FString& View : Run->Views) { ViewsJson.Add(MakeShared<FJsonValueString>(View)); }
		Run->Results->SetArrayField(TEXT("views"), ViewsJson);
		Run->Results->SetObjectField(TEXT("environment"), DescribeEnvironment(World));
		Run->Results->SetObjectField(TEXT("shots"), MakeShared<FJsonObject>());

#if CSV_PROFILER
		if (Run->bCsv && !FCsvProfiler::Get()->IsCapturing())
		{
			FCsvProfiler::Get()->BeginCapture(-1, OutputDir(), FString::Printf(TEXT("%s_%s.csv"), *Run->Label, *Run->Stamp));
		}
#else
		Run->bCsv = false;
#endif

		UE_LOGF(LogCoDevKitBench, Display, "codev.bench '%ls': %d cameras, %d warmup + %d frames each, csv=%d, views=%d.",
			*Run->Label, Run->Shots.Num(), Run->Warmup, Run->Frames, Run->bCsv ? 1 : 0, Run->Views.Num());

		GRun = MoveTemp(Run);
		ViewShot(*GRun);
		GRun->Ticker = FTSTicker::GetCoreTicker().AddTicker(FTickerDelegate::CreateStatic(&Tick));
	}

	static FAutoConsoleCommandWithWorldAndArgs CmdBench(
		TEXT("codev.bench"),
		TEXT("CoDevKit camera benchmark: codev.bench [frames=300] [warmup=180] [quit=1] [shots=1] [csv=1] [views=a+b] [viewframes=30] [label=name] [tag=Bench]"),
		FConsoleCommandWithWorldAndArgsDelegate::CreateStatic(&Start));
}
