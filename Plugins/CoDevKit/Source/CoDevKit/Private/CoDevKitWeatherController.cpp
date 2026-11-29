#include "CoDevKitWeatherController.h"

#include "Components/InstancedStaticMeshComponent.h"
#include "Components/PrimitiveComponent.h"
#include "Components/SceneCaptureComponent2D.h"
#include "Engine/DirectionalLight.h"
#include "Engine/Engine.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Engine/World.h"
#include "EngineUtils.h"
#include "HAL/IConsoleManager.h"
#include "Materials/MaterialParameterCollection.h"
#include "Materials/MaterialParameterCollectionInstance.h"
#include "Misc/App.h"

static const TCHAR* DefaultCollectionPath = TEXT("/CoDevKit/Retrofit/Weather/MPC_CDK_Weather.MPC_CDK_Weather");
static const TCHAR* RainMaskTargetPath = TEXT("/CoDevKit/Retrofit/Weather/RT_CDK_RainMask.RT_CDK_RainMask");

bool ACoDevKitWeatherController::bConsoleOverride = false;

ACoDevKitWeatherController::ACoDevKitWeatherController()
{
	PrimaryActorTick.bCanEverTick = true;
	PrimaryActorTick.bStartWithTickEnabled = true;
	RootComponent = CreateDefaultSubobject<USceneComponent>(TEXT("Root"));
}

UMaterialParameterCollection* ACoDevKitWeatherController::LoadDefaultCollection()
{
	return LoadObject<UMaterialParameterCollection>(nullptr, DefaultCollectionPath);
}

UTextureRenderTarget2D* ACoDevKitWeatherController::LoadRainMaskTarget()
{
	return LoadObject<UTextureRenderTarget2D>(nullptr, RainMaskTargetPath);
}

void ACoDevKitWeatherController::ApplyToWorld(UWorld* World, UMaterialParameterCollection* InCollection, float InWetness, float InPuddles, float InSnow,
                                              float InWetRoughness, float InRain)
{
	if (!World || !InCollection)
	{
		return;
	}
	if (UMaterialParameterCollectionInstance* Instance = World->GetParameterCollectionInstance(InCollection))
	{
		Instance->SetScalarParameterValue(TEXT("Wetness"), FMath::Clamp(InWetness, 0.f, 1.f));
		Instance->SetScalarParameterValue(TEXT("Puddles"), FMath::Clamp(InPuddles, 0.f, 1.f));
		Instance->SetScalarParameterValue(TEXT("Snow"), FMath::Clamp(InSnow, 0.f, 1.f));
		if (InWetRoughness >= 0.f)
		{
			Instance->SetScalarParameterValue(TEXT("WetRoughness"), FMath::Clamp(InWetRoughness, 0.f, 1.f));
		}
		if (InRain >= 0.f)
		{
			Instance->SetScalarParameterValue(TEXT("Rain"), FMath::Clamp(InRain, 0.f, 1.f));
		}
	}
}

void ACoDevKitWeatherController::SetWeather(float InWetness, float InPuddles, float InSnow)
{
	Wetness = InWetness;
	Puddles = InPuddles;
	Snow = InSnow;
	Push();
}

void ACoDevKitWeatherController::Push()
{
	if (!Collection)
	{
		Collection = LoadDefaultCollection();
	}
	UWorld* World = GetWorld();
	if (!World || !Collection)
	{
		return;
	}
	// The mask area is level data, not weather: it's written even while a console override drives the weather values.
	if (UMaterialParameterCollectionInstance* Instance = World->GetParameterCollectionInstance(Collection))
	{
		Instance->SetVectorParameterValue(TEXT("RainMaskArea"), bUseRainMask ? RainMaskArea : FLinearColor(0, 0, 0, 0));
		PushAge(Instance);
	}
	if (!bConsoleOverride)
	{
		// Manual sliders act as a minimum; rain adds what it has built up.
		const float EffWet = bWetFromRain ? FMath::Max(Wetness, RainWetness) : Wetness;
		const float EffPuddles = bWetFromRain ? FMath::Max(Puddles, RainPuddles) : Puddles;
		ApplyToWorld(World, Collection, EffWet, EffPuddles, Snow, WetRoughness, Rain);
	}
}

FVector ACoDevKitWeatherController::SunDirection() const
{
	if (bSunFromLevel && GetWorld())
	{
		if (!CachedSun.IsValid())  // looked up once, not every tick
		{
			for (TActorIterator<ADirectionalLight> It(GetWorld()); It; ++It)
			{
				CachedSun = *It;
				break;
			}
		}
		if (CachedSun.IsValid())
		{
			return -CachedSun->GetActorForwardVector();  // light travels along forward; the sun is the other way
		}
	}
	return FRotator(SunPitch, SunYaw, 0.f).Vector();
}

void ACoDevKitWeatherController::PushAge(UMaterialParameterCollectionInstance* Instance) const
{
	auto C = [](float V) { return FMath::Clamp(V, 0.f, 1.f); };
	Instance->SetVectorParameterValue(TEXT("AgeA"), FLinearColor(C(Age), C(SunFade), C(Grime), C(Streaks)));
	Instance->SetVectorParameterValue(TEXT("AgeB"), FLinearColor(C(Dust), C(Ash), C(Moss), C(Rust)));
	const FVector Sun = SunDirection().GetSafeNormal();
	Instance->SetVectorParameterValue(TEXT("SunDirection"), FLinearColor(Sun.X, Sun.Y, Sun.Z, 0.f));
	const FVector2D Wind(FMath::Cos(FMath::DegreesToRadians(WindYaw)), FMath::Sin(FMath::DegreesToRadians(WindYaw)));
	// Z = ground height for the splash band along the bottom of walls (the controller sits on the ground).
	Instance->SetVectorParameterValue(TEXT("Wind"), FLinearColor(Wind.X, Wind.Y, GetActorLocation().Z, 0.f));
}

void ACoDevKitWeatherController::CaptureRainMask()
{
	UWorld* World = GetWorld();
	UTextureRenderTarget2D* Target = LoadRainMaskTarget();
	if (!World || !Target || !FApp::CanEverRender())
	{
		return;
	}
	const FVector Centre = GetActorLocation();
	const float Half = RainMaskSize * 0.5f;
	const FBox2D Area(FVector2D(Centre.X - Half, Centre.Y - Half), FVector2D(Centre.X + Half, Centre.Y + Half));

	// Find the top of everything in the area (the camera goes above it) and what to leave out: tagged actors, and
	// anything far larger than the area (sky spheres, distant backdrops) that would otherwise cover it all.
	float TopZ = Centre.Z;
	TArray<AActor*> Hidden;
	TArray<UPrimitiveComponent*> HiddenComps;
	auto TooBig = [this](const FBox& B) { return B.GetSize().X > RainMaskSize * 2.f || B.GetSize().Y > RainMaskSize * 2.f; };
	for (TActorIterator<AActor> It(World); It; ++It)
	{
		AActor* Actor = *It;
		if (Actor == this || Actor->IsHidden())
		{
			continue;
		}
		if (Actor->ActorHasTag(RainMaskIgnoreTag))
		{
			Hidden.Add(Actor);
			continue;
		}
		// Leave out single primitives far larger than the area (sky spheres, distant backdrops) — per component, not
		// per actor: instanced components (foliage, instanced props) also have level-sized bounds but are made of small
		// pieces that do shelter what's below (a jungle canopy over the ground).
		TInlineComponentArray<UPrimitiveComponent*> Prims(Actor);
		for (UPrimitiveComponent* Prim : Prims)
		{
			if (!Prim || !Prim->IsRegistered() || !Prim->IsVisible())
			{
				continue;
			}
			const FBox B = Prim->Bounds.GetBox();
			if (TooBig(B) && !Prim->IsA<UInstancedStaticMeshComponent>())
			{
				HiddenComps.Add(Prim);
				continue;
			}
			const FBox2D Footprint(FVector2D(B.Min), FVector2D(B.Max));
			if (Footprint.Intersect(Area) && !TooBig(B))
			{
				TopZ = FMath::Max(TopZ, static_cast<float>(B.Max.Z));
			}
		}
	}
	const float CaptureZ = TopZ + 500.f;

	if (!RainMaskCapture)
	{
		RainMaskCapture = NewObject<USceneCaptureComponent2D>(this, TEXT("RainMaskCapture"), RF_Transient);
		RainMaskCapture->bCaptureEveryFrame = false;
		RainMaskCapture->bCaptureOnMovement = false;
		RainMaskCapture->ProjectionType = ECameraProjectionMode::Orthographic;
		// Depth must be the distance from the camera: UE5's automatic ortho planes shift the near plane, which makes
		// scene depth relative to it and puts everything "under" something.
		RainMaskCapture->bAutoCalculateOrthoPlanes = false;
		RainMaskCapture->bUpdateOrthoPlanes = false;
		// Scene colour + depth in alpha runs the full renderer, so Nanite geometry is included; a depth-only capture
		// (SCS_SceneDepth) misses Nanite meshes and would only see non-Nanite ground under the whole city.
		RainMaskCapture->CaptureSource = ESceneCaptureSource::SCS_SceneColorSceneDepth;
		RainMaskCapture->RegisterComponentWithWorld(World);
	}
	RainMaskCapture->TextureTarget = Target;
	RainMaskCapture->OrthoWidth = RainMaskSize;
	RainMaskCapture->HiddenActors.Reset();
	RainMaskCapture->HiddenComponents.Reset();
	for (AActor* Actor : Hidden)
	{
		RainMaskCapture->HiddenActors.Add(Actor);
	}
	for (UPrimitiveComponent* Prim : HiddenComps)
	{
		RainMaskCapture->HideComponent(Prim);
	}
	RainMaskCapture->SetWorldLocationAndRotation(FVector(Centre.X, Centre.Y, CaptureZ), FRotator(-90.f, 0.f, 0.f));
	RainMaskCapture->CaptureScene();

	RainMaskArea = FLinearColor(Centre.X, Centre.Y, RainMaskSize, CaptureZ);
	bRainMaskDirty = false;
	Push();
	UE_LOG(LogTemp, Display, TEXT("CoDevKit weather: rain mask captured (%.0f m square at %.0f,%.0f, camera Z %.0f, %d actors + %d oversized components left out)"),
		RainMaskSize / 100.f, Centre.X, Centre.Y, CaptureZ, Hidden.Num(), HiddenComps.Num());
}

void ACoDevKitWeatherController::Tick(float DeltaSeconds)
{
	Super::Tick(DeltaSeconds);
	if (bWetFromRain)
	{
		// While it rains, wetness rises towards the rain intensity; afterwards it dries (puddles twice as slowly).
		const float Dt = FMath::Min(DeltaSeconds, 0.25f);
		if (Rain > 0.01f)
		{
			RainWetness = FMath::Min(1.f, RainWetness + Dt * Rain / FMath::Max(SoakTime, 1.f));
			RainPuddles = FMath::Min(Rain, RainPuddles + Dt * Rain / FMath::Max(PuddleFillTime, 1.f));
		}
		else
		{
			RainWetness = FMath::Max(0.f, RainWetness - Dt / FMath::Max(DryTime, 1.f));
			RainPuddles = FMath::Max(0.f, RainPuddles - Dt / FMath::Max(DryTime * 2.f, 1.f));
		}
	}
	if (bUseRainMask && bRainMaskDirty)
	{
		CaptureRainMask();  // deferred to a tick so the level's scene exists
	}
	Push();
}

void ACoDevKitWeatherController::OnConstruction(const FTransform& Transform)
{
	Super::OnConstruction(Transform);
	// Moving the controller or changing the area invalidates the mask.
	const FVector Centre = GetActorLocation();
	if (!FMath::IsNearlyEqual(RainMaskArea.R, Centre.X, 1.f) || !FMath::IsNearlyEqual(RainMaskArea.G, Centre.Y, 1.f)
		|| !FMath::IsNearlyEqual(RainMaskArea.B, RainMaskSize, 1.f))
	{
		bRainMaskDirty = true;
	}
	Push();
}

void ACoDevKitWeatherController::BeginPlay()
{
	Super::BeginPlay();
	bRainMaskDirty = true;
}

static FAutoConsoleCommandWithWorldAndArgs GCoDevKitAgeCommand(
	TEXT("codev.age"),
	TEXT("CoDevKit: set the age retrofit on every Weather Controller. codev.age <age 0-1> [sunfade grime streaks moss rust dust ash] (each 0-1; omitted = unchanged)"),
	FConsoleCommandWithWorldAndArgsDelegate::CreateLambda([](const TArray<FString>& Args, UWorld* World)
	{
		if (!World)
		{
			return;
		}
		int32 Count = 0;
		for (TActorIterator<ACoDevKitWeatherController> It(World); It; ++It)
		{
			ACoDevKitWeatherController* C = *It;
			float* Fields[] = { &C->Age, &C->SunFade, &C->Grime, &C->Streaks, &C->Moss, &C->Rust, &C->Dust, &C->Ash };
			for (int32 i = 0; i < Args.Num() && i < UE_ARRAY_COUNT(Fields); ++i)
			{
				*Fields[i] = FMath::Clamp(FCString::Atof(*Args[i]), 0.f, 1.f);
			}
			C->Push();
			++Count;
		}
		UE_LOG(LogTemp, Display, TEXT("codev.age: %s on %d controller(s)"), *FString::Join(Args, TEXT(" ")), Count);
	}));

static FAutoConsoleCommandWithWorldAndArgs GCoDevKitWeatherCommand(
	TEXT("codev.weather"),
	TEXT("CoDevKit: set retrofitted weather. codev.weather <wetness 0-1> [puddles 0-1] [snow 0-1] [wet roughness 0-1] [rain 0-1] | codev.weather off"),
	FConsoleCommandWithWorldAndArgsDelegate::CreateLambda([](const TArray<FString>& Args, UWorld* World)
	{
		if (Args.Num() > 0 && Args[0].Equals(TEXT("off"), ESearchCase::IgnoreCase))
		{
			ACoDevKitWeatherController::bConsoleOverride = false;
			UE_LOG(LogTemp, Display, TEXT("codev.weather: console override off (controllers drive the values again)"));
			return;
		}
		UMaterialParameterCollection* Collection = ACoDevKitWeatherController::LoadDefaultCollection();
		if (!Collection)
		{
			UE_LOG(LogTemp, Warning, TEXT("codev.weather: %s not found — run the weather retrofit first"), DefaultCollectionPath);
			return;
		}
		if (!World)
		{
			UE_LOG(LogTemp, Warning, TEXT("codev.weather: no world (run it from the game or editor console)"));
			return;
		}
		const float Wet = Args.Num() > 0 ? FCString::Atof(*Args[0]) : 1.f;
		const float Pud = Args.Num() > 1 ? FCString::Atof(*Args[1]) : 0.f;
		const float Sno = Args.Num() > 2 ? FCString::Atof(*Args[2]) : 0.f;
		const float WetRough = Args.Num() > 3 ? FCString::Atof(*Args[3]) : -1.f;
		const float RainAmount = Args.Num() > 4 ? FCString::Atof(*Args[4]) : -1.f;
		ACoDevKitWeatherController::bConsoleOverride = true;
		ACoDevKitWeatherController::ApplyToWorld(World, Collection, Wet, Pud, Sno, WetRough, RainAmount);
		UE_LOG(LogTemp, Display, TEXT("codev.weather: wetness %.2f puddles %.2f snow %.2f wet roughness %s rain %s"), Wet, Pud, Sno,
		       WetRough >= 0.f ? *FString::SanitizeFloat(WetRough) : TEXT("(unchanged)"),
		       RainAmount >= 0.f ? *FString::SanitizeFloat(RainAmount) : TEXT("(unchanged)"));
	}));
