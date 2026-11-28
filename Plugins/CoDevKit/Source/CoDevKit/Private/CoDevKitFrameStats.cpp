#include "CoDevKitFrameStats.h"

#include "Dom/JsonObject.h"
#include "DynamicRHI.h"
#include "RHIStats.h"
#include "RenderTimer.h"
#include "Serialization/JsonSerializer.h"
#include "Serialization/JsonWriter.h"

namespace CoDevKit
{
	FFrameSample FFrameSample::Capture(float DeltaTime)
	{
		FFrameSample S;
		S.FrameMs = DeltaTime * 1000.0;
		S.GameMs = FPlatformTime::ToMilliseconds(GGameThreadTime);
		S.RenderMs = FPlatformTime::ToMilliseconds(GRenderThreadTime);
		S.RHIMs = FPlatformTime::ToMilliseconds(GRHIThreadTime);
		S.GpuMs = FPlatformTime::ToMilliseconds(RHIGetGPUFrameCycles(0));
		S.DrawCalls = GNumDrawCallsRHI[0];
		S.Primitives = GNumPrimitivesDrawnRHI[0];
		return S;
	}

	static TSharedPtr<FJsonObject> SummariseField(const TArray<FFrameSample>& Samples, double FFrameSample::* Field)
	{
		TArray<double> Values;
		Values.Reserve(Samples.Num());
		double Sum = 0;
		for (const FFrameSample& S : Samples)
		{
			Values.Add(S.*Field);
			Sum += S.*Field;
		}
		Values.Sort();

		auto Percentile = [&Values](double P)
		{
			const int32 Index = FMath::Clamp(FMath::FloorToInt32(P * (Values.Num() - 1)), 0, Values.Num() - 1);
			return Values[Index];
		};

		TSharedPtr<FJsonObject> Out = MakeShared<FJsonObject>();
		Out->SetNumberField(TEXT("avg"), Values.Num() ? Sum / Values.Num() : 0.0);
		Out->SetNumberField(TEXT("median"), Values.Num() ? Percentile(0.5) : 0.0);
		Out->SetNumberField(TEXT("p95"), Values.Num() ? Percentile(0.95) : 0.0);
		Out->SetNumberField(TEXT("p99"), Values.Num() ? Percentile(0.99) : 0.0);
		Out->SetNumberField(TEXT("max"), Values.Num() ? Values.Last() : 0.0);
		return Out;
	}

	static TSharedPtr<FJsonObject> SummariseHitches(const TArray<FFrameSample>& Samples)
	{
		// Frame-time stability: how many frames miss common targets, and how bad the worst run is.
		int32 Over16 = 0, Over33 = 0, Over50 = 0, Spikes = 0;
		TArray<double> Frames;
		for (const FFrameSample& S : Samples) { Frames.Add(S.FrameMs); }
		TArray<double> Sorted = Frames;
		Sorted.Sort();
		const double Median = Sorted.Num() ? Sorted[Sorted.Num() / 2] : 0.0;
		for (double Ms : Frames)
		{
			Over16 += Ms > 16.667 ? 1 : 0;
			Over33 += Ms > 33.333 ? 1 : 0;
			Over50 += Ms > 50.0 ? 1 : 0;
			Spikes += (Median > 0 && Ms > 2.0 * Median) ? 1 : 0;   // hitch relative to this shot's own pace
		}
		TSharedPtr<FJsonObject> Out = MakeShared<FJsonObject>();
		Out->SetNumberField(TEXT("frames_over_16_7ms"), Over16);
		Out->SetNumberField(TEXT("frames_over_33_3ms"), Over33);
		Out->SetNumberField(TEXT("frames_over_50ms"), Over50);
		Out->SetNumberField(TEXT("spikes_over_2x_median"), Spikes);
		return Out;
	}

	TSharedRef<FJsonObject> SummariseSamples(const TArray<FFrameSample>& Samples)
	{
		TSharedRef<FJsonObject> Out = MakeShared<FJsonObject>();
		Out->SetNumberField(TEXT("frames"), Samples.Num());
		Out->SetObjectField(TEXT("frame_ms"), SummariseField(Samples, &FFrameSample::FrameMs));
		Out->SetObjectField(TEXT("game_ms"), SummariseField(Samples, &FFrameSample::GameMs));
		Out->SetObjectField(TEXT("render_ms"), SummariseField(Samples, &FFrameSample::RenderMs));
		Out->SetObjectField(TEXT("rhi_ms"), SummariseField(Samples, &FFrameSample::RHIMs));
		Out->SetObjectField(TEXT("gpu_ms"), SummariseField(Samples, &FFrameSample::GpuMs));
		Out->SetObjectField(TEXT("draw_calls"), SummariseField(Samples, &FFrameSample::DrawCalls));
		Out->SetObjectField(TEXT("primitives"), SummariseField(Samples, &FFrameSample::Primitives));
		Out->SetObjectField(TEXT("hitches"), SummariseHitches(Samples));
		return Out;
	}

	FString JsonToString(const TSharedRef<FJsonObject>& Object)
	{
		FString Out;
		TSharedRef<TJsonWriter<>> Writer = TJsonWriterFactory<>::Create(&Out);
		FJsonSerializer::Serialize(Object, Writer);
		return Out;
	}
}
