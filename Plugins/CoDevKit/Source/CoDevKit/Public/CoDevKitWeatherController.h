#pragma once

#include "CoreMinimal.h"
#include "GameFramework/Actor.h"
#include "CoDevKitWeatherController.generated.h"

class UMaterialParameterCollection;

/**
 * Drives the global weather values that retrofitted materials read (CoDevKit Retrofit, "weather").
 *
 * Place one in a level. It writes Wetness / Puddles / Snow into the weather Material Parameter Collection
 * every frame, in the editor and in game, so the sliders preview live. Values can also be set from
 * Blueprint, Sequencer (the properties are interp-able) or the console:
 *
 *     codev.weather <wetness> [puddles] [snow]      e.g.  codev.weather 1 0.6 0
 *
 * The console command writes the collection directly, so it works with or without a controller.
 * While a console override is active, controllers stop writing (so benchmarks get the requested state).
 */
UCLASS(Blueprintable, meta = (DisplayName = "CoDevKit Weather Controller"))
class CODEVKIT_API ACoDevKitWeatherController : public AActor
{
	GENERATED_BODY()

public:
	ACoDevKitWeatherController();

	/** Collection the retrofitted materials read. Default: /CoDevKit/Retrofit/Weather/MPC_CDK_Weather. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Weather")
	TObjectPtr<UMaterialParameterCollection> Collection;

	/** 0 = dry, 1 = soaked. Darkens porous surfaces and makes them glossy. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Weather", meta = (ClampMin = "0", ClampMax = "1"))
	float Wetness = 0.f;

	/** 0 = none, 1 = most up-facing surfaces. Puddles only appear where it is wet. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Weather", meta = (ClampMin = "0", ClampMax = "1"))
	float Puddles = 0.f;

	/** 0 = none, 1 = full cover on up-facing surfaces. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Weather", meta = (ClampMin = "0", ClampMax = "1"))
	float Snow = 0.f;

	/**
	 * Roughness wet surfaces move towards. Lower = glossier but more expensive: Lumen only traces reflections on
	 * surfaces below r.Lumen.Reflections.MaxRoughnessToTrace (0.4 by default). Measured on Hong Kong (Epic): 0.08 costs
	 * ~+1.3 ms GPU in Lumen reflections; at or above ~0.4 wet surfaces stay on the cheap rough-reflection path.
	 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Weather", meta = (ClampMin = "0", ClampMax = "1"))
	float WetRoughness = 0.08f;

	/**
	 * 0 = no rain falling, 1 = heavy rain. Ripples in puddles (High/Epic), and with Wet From Rain on, surfaces get wet
	 * and puddles fill while it rains, then dry after it stops.
	 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Weather", meta = (ClampMin = "0", ClampMax = "1"))
	float Rain = 0.f;

	/** Rain makes things wet over time and they dry afterwards. Wetness / Puddles sliders still work as a minimum. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Weather|Rain")
	bool bWetFromRain = true;

	/** Seconds of steady rain to soak surfaces fully. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Weather|Rain", meta = (ClampMin = "1", EditCondition = "bWetFromRain"))
	float SoakTime = 30.f;

	/** Seconds of rain to fill puddles (slower than soaking). */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Weather|Rain", meta = (ClampMin = "1", EditCondition = "bWetFromRain"))
	float PuddleFillTime = 90.f;

	/** Seconds for soaked surfaces to dry after the rain stops; puddles take twice as long. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Weather|Rain", meta = (ClampMin = "1", EditCondition = "bWetFromRain"))
	float DryTime = 180.f;

	/** Wetness / puddles built up by rain so far (read-only, for Blueprint and debugging). */
	UPROPERTY(VisibleInstanceOnly, BlueprintReadOnly, Transient, Category = "Weather|Rain")
	float RainWetness = 0.f;

	UPROPERTY(VisibleInstanceOnly, BlueprintReadOnly, Transient, Category = "Weather|Rain")
	float RainPuddles = 0.f;

	// ---- Age (CoDevKit "age" retrofit). Each effect = its own slider + Age × a default weight, so one Age slider ages
	// everything and the others fine-tune. All 0 = no change.

	/** Overall age, 0 = new, 1 = decades. Drives sun fade, grime, streaks, moss and rust together. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Age", meta = (ClampMin = "0", ClampMax = "1"))
	float Age = 0.f;

	/** Colours bleach and desaturate where surfaces face the sun and are open to the sky. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Age", meta = (ClampMin = "0", ClampMax = "1"))
	float SunFade = 0.f;

	/** Dirt where rain doesn't wash: under ledges and in recesses, plus a splash band along the bottom of walls. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Age", meta = (ClampMin = "0", ClampMax = "1"))
	float Grime = 0.f;

	/** Dark vertical water stains running down walls. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Age", meta = (ClampMin = "0", ClampMax = "1"))
	float Streaks = 0.f;

	/** Moss and lichen on damp, shaded faces (gets rain, rarely faces the sun). */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Age", meta = (ClampMin = "0", ClampMax = "1"))
	float Moss = 0.f;

	/** Rust on metallic surfaces, heavier where sheltered and damp. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Age", meta = (ClampMin = "0", ClampMax = "1"))
	float Rust = 0.f;

	/** Sand / dust settling on up-facing surfaces, piling on the side facing away from the wind. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Age", meta = (ClampMin = "0", ClampMax = "1"))
	float Dust = 0.f;

	/** Ash / soot cover (dark), like Dust. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Age", meta = (ClampMin = "0", ClampMax = "1"))
	float Ash = 0.f;

	/** Direction the wind blows towards (degrees, 0 = +X). Dust piles on faces turned away from it. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Interp, Category = "Age")
	float WindYaw = 0.f;

	/** Take the sun direction from the level's directional light (else use SunYaw / SunPitch). */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Age")
	bool bSunFromLevel = true;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Age", meta = (EditCondition = "!bSunFromLevel"))
	float SunYaw = 45.f;

	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Age", meta = (EditCondition = "!bSunFromLevel"))
	float SunPitch = 50.f;

	/**
	 * Rain mask: a top-down depth capture of the area around RainMaskCenter. Surfaces under something (roofs, awnings,
	 * balconies, pipes) stay dry and get no puddles or snow. Medium material quality and above.
	 * Recapture after moving the controller or changing the level: click "Capture Rain Mask" (also captured on play).
	 */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Weather|Rain Mask")
	bool bUseRainMask = true;

	/** Width of the square area the mask covers, in cm, centred on the controller. 2048 px → ~15 cm per pixel at 300 m. */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Weather|Rain Mask", meta = (ClampMin = "1000", EditCondition = "bUseRainMask"))
	float RainMaskSize = 30000.f;

	/** Actors with this tag are left out of the mask (e.g. a sky sphere, or things rain should pass through). */
	UPROPERTY(EditAnywhere, BlueprintReadWrite, Category = "Weather|Rain Mask", meta = (EditCondition = "bUseRainMask"))
	FName RainMaskIgnoreTag = TEXT("CDK:NoRainMask");

	/** Capture the rain mask now (top-down depth of everything in the area). */
	UFUNCTION(CallInEditor, BlueprintCallable, Category = "Weather|Rain Mask")
	void CaptureRainMask();

	UFUNCTION(BlueprintCallable, Category = "CoDevKit|Weather")
	void SetWeather(float InWetness, float InPuddles, float InSnow);

	/** Write the values into a collection for a world (used by the controller and the console command). Negative = leave as is. */
	static void ApplyToWorld(UWorld* World, UMaterialParameterCollection* InCollection, float InWetness, float InPuddles, float InSnow,
	                         float InWetRoughness = -1.f, float InRain = -1.f);

	/** Loads the default collection shipped with the plugin. */
	static UMaterialParameterCollection* LoadDefaultCollection();

	virtual void Tick(float DeltaSeconds) override;
	virtual bool ShouldTickIfViewportsOnly() const override { return true; }
	virtual void OnConstruction(const FTransform& Transform) override;
	virtual void BeginPlay() override;

	/** Set while codev.weather is overriding the values (cleared with "codev.weather off"). */
	static bool bConsoleOverride;

	/** Render target the mask is captured into (shipped with the plugin, R32F 2048²). */
	static class UTextureRenderTarget2D* LoadRainMaskTarget();

	/** Write the current values to the collection (called every tick; public for the codev.age console command). */
	void Push();

private:
	void PushAge(class UMaterialParameterCollectionInstance* Instance) const;
	FVector SunDirection() const;

	mutable TWeakObjectPtr<class ADirectionalLight> CachedSun;

	UPROPERTY(Transient)
	TObjectPtr<class USceneCaptureComponent2D> RainMaskCapture;

	/** Capture on the next tick (after load, or when the area changed) — the scene must exist first. */
	bool bRainMaskDirty = true;
	/** Area last captured: (centre X, centre Y, size, capture height); Z = 0 means "no mask" to the material. */
	FLinearColor RainMaskArea = FLinearColor(0, 0, 0, 0);
};
