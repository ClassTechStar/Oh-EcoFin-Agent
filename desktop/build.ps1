# 桌面安装包构建（PowerShell）：前端 → PyInstaller onedir → Inno Setup 安装包 → release\
# 前置：Node 20+（npm）；.venv（requirements.txt + pyinstaller）；Inno Setup 7（默认路径见 $Iscc）
# 用法（仓库根目录）：
#   powershell -File desktop\build.ps1                  # 全流程
#   powershell -File desktop\build.ps1 -SkipFrontend    # 复用已构建的 frontend\dist
#   powershell -File desktop\build.ps1 -SkipPyinstaller # 仅重新编译安装脚本（调 .iss 时用）
param(
    [switch]$SkipFrontend,
    [switch]$SkipPyinstaller,
    [string]$Iscc = 'C:\Program Files\Inno Setup 7\ISCC.exe'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'

function Assert-LastExit([string]$Step) {
    if ($LASTEXITCODE -ne 0) { throw "$Step failed (exit=$LASTEXITCODE)" }
}

if (-not (Test-Path $python)) { throw "缺少虚拟环境：$python（先按 README 创建 .venv 并安装依赖 + pyinstaller）" }
if (-not (Test-Path $Iscc)) { throw "找不到 Inno Setup 编译器：$Iscc" }

# 1) 前端构建产物（PyInstaller spec 会把 frontend\dist 一并打入）
if (-not $SkipFrontend) {
    Push-Location "$root\frontend"
    npm run build
    Assert-LastExit 'npm run build'
    Pop-Location
}
if (-not (Test-Path "$root\frontend\dist\index.html")) { throw "frontend\dist 不存在：先执行 npm run build" }

# 2) 版本号（唯一来源 backend/version.py）→ finagent.exe 版本资源；并与安装脚本的 MyAppVersion 对账
Push-Location $root
$version = & $python -c "from backend.version import APP_VERSION; print(APP_VERSION)"
Assert-LastExit 'read APP_VERSION'
$iss = Get-Content "$root\installer\windows\oh-ecofin-agent.iss" -Raw -Encoding UTF8
if (-not $iss.Contains('#define MyAppVersion "' + $version + '"')) {
    throw "版本号不一致：installer\windows\oh-ecofin-agent.iss 的 MyAppVersion 不是 $version（见 README 发布清单）"
}
& $python "$root\desktop\gen_version_info.py"
Assert-LastExit 'gen_version_info'
Pop-Location

# 3) PyInstaller onedir（产物 desktop\dist\finagent\）
if (-not $SkipPyinstaller) {
    Push-Location $root
    & $python -m PyInstaller desktop/finagent.spec --noconfirm --workpath desktop/build --distpath desktop/dist
    Assert-LastExit 'pyinstaller'
    Pop-Location
}
$exe = "$root\desktop\dist\finagent\finagent.exe"
if (-not (Test-Path $exe)) { throw "未找到主程序：$exe" }

# 4) Inno Setup（产物 installer\windows\out\OhEcoFinAgent-Setup-<版本>.exe）
Push-Location "$root\installer\windows"
& $Iscc oh-ecofin-agent.iss
Assert-LastExit 'ISCC'
Pop-Location
$setup = "$root\installer\windows\out\OhEcoFinAgent-Setup-$version.exe"
if (-not (Test-Path $setup)) { throw "未找到安装包：$setup" }

# 5) release\（不入库）+ SHA-256
New-Item -ItemType Directory -Force "$root\release" | Out-Null
$target = "$root\release\OhEcoFinAgent-Setup-$version.exe"
Copy-Item $setup $target -Force
$hash = (Get-FileHash $target -Algorithm SHA256).Hash.ToLower()
Write-Host "Release: $target"
Write-Host "SHA-256: $hash"
