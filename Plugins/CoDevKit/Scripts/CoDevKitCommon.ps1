# Shared helpers for CoDevKit scripts. Dot-source it: . "$PSScriptRoot\CoDevKitCommon.ps1"

function Resolve-UnrealEngineRoot([string]$UProject) {
    # Returns the engine root folder (the one containing Engine\) for a .uproject's EngineAssociation.
    $assoc = (Get-Content $UProject -Raw | ConvertFrom-Json).EngineAssociation
    $root = $null
    if ($assoc -match '^\d+\.\d+') {
        # Launcher install: LauncherInstalled.dat lists UE_<version> install locations.
        $dat = "$env:ProgramData\Epic\UnrealEngineLauncher\LauncherInstalled.dat"
        if (Test-Path $dat) {
            $entry = (Get-Content $dat -Raw | ConvertFrom-Json).InstallationList |
                Where-Object { $_.AppName -eq "UE_$assoc" } | Select-Object -First 1
            if ($entry) { $root = $entry.InstallLocation }
        }
        if (-not $root) {
            $key = "HKLM:\SOFTWARE\EpicGames\Unreal Engine\$assoc"
            if (Test-Path $key) { $root = (Get-ItemProperty $key).InstalledDirectory }
        }
    } elseif ($assoc) {
        # Source/custom build registered by GUID.
        $builds = "HKCU:\Software\Epic Games\Unreal Engine\Builds"
        if (Test-Path $builds) { $root = (Get-ItemProperty $builds).$assoc }
    }
    if (-not $root) { throw "Could not resolve engine for EngineAssociation '$assoc'. Pass -Engine <path to UnrealEditor.exe>." }
    return $root
}

function Resolve-EnginePython([string]$UProject) {
    # The engine ships a full CPython; CoDevKit's pure-Python tools (profile, compare, report) run on it.
    $py = Join-Path (Resolve-UnrealEngineRoot $UProject) "Engine\Binaries\ThirdParty\Python3\Win64\python.exe"
    if (-not (Test-Path $py)) { throw "Engine Python not found at $py" }
    return $py
}

function Resolve-UnrealEditor([string]$UProject, [switch]$Cmd) {
    $exeName = if ($Cmd) { "UnrealEditor-Cmd.exe" } else { "UnrealEditor.exe" }
    $exe = Join-Path (Resolve-UnrealEngineRoot $UProject) "Engine\Binaries\Win64\$exeName"
    if (-not (Test-Path $exe)) { throw "$exeName not found at $exe" }
    return $exe
}
