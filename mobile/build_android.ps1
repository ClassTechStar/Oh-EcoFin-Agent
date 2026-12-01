# Android standalone APK build (embedded Python backend, no desktop pairing)
# Prereqs: Node 20+ / JDK 21 (JAVA_HOME) / Android SDK / build-machine Python (.venv)
#   FINAGENT_BUILD_PYTHON overrides buildPython path

param(
    [switch]$Debug
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

function Assert-LastExit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit=$LASTEXITCODE)" }
}

# 1) Frontend build
Push-Location "$root\frontend"
npm run build
Assert-LastExit 'npm run build'
Pop-Location

# 2) Sync frontend dist -> Capacitor webDir (www)
robocopy "$root\frontend\dist" "$root\mobile\www" /MIR /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { throw "www sync failed (robocopy exit=$LASTEXITCODE)" }

# 3) Stage backend/frontend/cassettes -> Chaquopy python source set
& "$root\.venv\Scripts\python.exe" "$root\mobile\stage_android.py"
Assert-LastExit 'stage_android'

# 4) Capacitor sync (web assets / plugins / config)
Push-Location "$root\mobile"
npx cap sync android
Assert-LastExit 'cap sync'
Pop-Location

# 5) Gradle packaging
Push-Location "$root\mobile\android"
$env:JAVA_HOME = Join-Path $env:USERPROFILE '.jdks\jdk-21'
if ($Debug) {
    .\gradlew.bat assembleDebug --console=plain
    Assert-LastExit 'gradle assembleDebug'
    Write-Host "Output: mobile\android\app\build\outputs\apk\debug\app-debug.apk"
} else {
    .\gradlew.bat assembleRelease --console=plain
    Assert-LastExit 'gradle assembleRelease'
    Write-Host "Output: mobile\android\app\build\outputs\apk\release\app-release.apk"
}
Pop-Location
