#pragma once

#include "CoreMinimal.h"

class FJsonObject;

namespace CoDevKit
{
	/** One frame of timing data, read from the engine's global stat counters. */
	struct FFrameSample
	{
		double FrameMs = 0;
		double GameMs = 0;
		double RenderMs = 0;
		double RHIMs = 0;
		double GpuMs = 0;
		double DrawCalls = 0;
		double Primitives = 0;

		/** Samples the current globals. DeltaTime is the frame's delta in seconds. */
		CODEVKIT_API static FFrameSample Capture(float DeltaTime);
	};

	/**
	 * Summarises a set of samples as a JSON object:
	 * { "frames": N, "<metric>": { "avg", "median", "p95", "p99", "max" }, ..., "hitches": {...} }
	 * Metrics: frame_ms, game_ms, render_ms, rhi_ms, gpu_ms, draw_calls, primitives.
	 * hitches: frames_over_16_7ms, frames_over_33_3ms, frames_over_50ms, spikes_over_2x_median.
	 */
	CODEVKIT_API TSharedRef<FJsonObject> SummariseSamples(const TArray<FFrameSample>& Samples);

	/** Serialises a JSON object to a string (condensed). */
	CODEVKIT_API FString JsonToString(const TSharedRef<FJsonObject>& Object);
}
