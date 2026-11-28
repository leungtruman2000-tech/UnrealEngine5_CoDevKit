#pragma once

#include "CoreMinimal.h"

namespace CoDevKitPython
{
	/**
	 * Evaluate a Python expression that returns base64-encoded UTF-8 JSON (codevkit.validate / codevkit.panel entry
	 * points) and decode it. Base64 keeps the value intact through Python's repr. Returns false with OutError set if
	 * Python isn't available or the expression raised.
	 */
	bool EvalJson(const FString& Expression, FString& OutJson, FString& OutError);

	/** Quote a string as a Python literal. */
	FString Quote(const FString& Value);
}
