# Android standalone APK build (embedded Python backend, no desktop pairing)
# Prereqs: Node 20+ / JDK 21 (JAVA_HOME) / Android SDK / build-machine Python (.venv)
#   FINAGENT_BUILD_PYTHON overrides buildPython path
# Release: 签名配置取自仓库外（FINAGENT_SIGNING_PROPERTIES / ~/.oh-ecofin-signing/，见 build.gradle），
#   缺失即构建失败（不回退 debug 签名）；构建后 scripts/verify_apk.py 校验指纹/版本/权限并复制到 release/

param(
    [switch]$Debug,
    [switch]$SkipVerify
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
if (-not (Test-Path local.properties) -and (Test-Path (Join-Path $env:LOCALAPPDATA 'Android\Sdk\platforms'))) {
    # SDK 位置：Gradle 需要 local.properties（路径必须用正斜杠）或 ANDROID_HOME
    "sdk.dir=$($env:LOCALAPPDATA.Replace('\', '/'))/Android/Sdk" | Set-Content local.properties -Encoding ASCII
}
if ($Debug) {
    .\gradlew.bat assembleDebug --console=plain
    Assert-LastExit 'gradle assembleDebug'
    $apk = "$root\mobile\android\app\build\outputs\apk\debug\app-debug.apk"
} else {
    # testReleaseUnitTest：应用内更新规则层单测（AppUpdateRulesTest）作为发版闸门
    .\gradlew.bat assembleRelease testReleaseUnitTest "-PfinagentRequireReleaseSigning=true" --console=plain
    Assert-LastExit 'gradle assembleRelease'
    $apk = "$root\mobile\android\app\build\outputs\apk\release\app-release.apk"
}
Pop-Location
Write-Host "Output: $apk"

# 6) Release: 发版校验（签名指纹 / 版本号 / 权限 / 最低系统）→ 复制到 release/
if (-not $Debug) {
    if (-not $SkipVerify) {
        & "$root\.venv\Scripts\python.exe" "$root\scripts\verify_apk.py" $apk
        Assert-LastExit 'verify_apk (APK 未通过发版校验，禁止分发)'
    }
    $version = & "$root\.venv\Scripts\python.exe" -c "from backend.version import APP_VERSION; print(APP_VERSION)"
    Assert-LastExit 'read APP_VERSION'
    New-Item -ItemType Directory -Force "$root\release" | Out-Null
    $target = "$root\release\OhEcoFin-Agent-$version.apk"
    Copy-Item $apk $target -Force
    Write-Host "Release: $target"
}
