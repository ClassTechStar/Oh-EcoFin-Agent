; Oh EcoFin Agent — Windows 安装包（Inno Setup 7）
; 编译：ISCC.exe installer\windows\oh-ecofin-agent.iss
; 产物：installer\windows\out\OhEcoFinAgent-Setup-1.1.3.exe
;
; 打包内容：desktop\dist\finagent（PyInstaller onedir，含 backend + frontend/dist
; + 冻结卡带 + 迷你目录 seed + WebView2 引导安装器）。
; 数据目录：安装态由 desktop/main.py 指向 %LOCALAPPDATA%\OhEcoFinAgent\data，
; 卸载不带走用户数据。

#define MyAppName "Oh EcoFin Agent"
#define MyAppNameCN "哦经金智能体"
#define MyAppVersion "1.1.3"
#define MyAppExeName "finagent.exe"
#define MyAppId "{8E4F2A90-3D6C-4B7A-9E1F-2C5A7D8B9C01}"

[Setup]
AppId={{#MyAppId}
AppName={#MyAppName} {#MyAppNameCN}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppNameCN} {#MyAppVersion}
AppPublisher=Oh-EcoFin-Agent
AppPublisherURL=https://github.com/ClassTechStar/Oh-EcoFin-Agent
AppSupportURL=https://github.com/ClassTechStar/Oh-EcoFin-Agent/issues
DefaultDirName={autopf}\OhEcoFinAgent
DirExistsWarning=no
DisableDirPage=no
DefaultGroupName={#MyAppNameCN}
DisableProgramGroupPage=no
LicenseFile=..\..\LICENSE
OutputDir=out
OutputBaseFilename=OhEcoFinAgent-Setup-{#MyAppVersion}
SetupIconFile=assets\finagent.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
MinVersion=10.0
PrivilegesRequired=admin
ChangesEnvironment=no
Uninstallable=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式(&D)"; \
    GroupDescription: "附加图标："

[Files]
; 主程序（PyInstaller onedir 全量）
Source: "..\..\desktop\dist\finagent\*"; DestDir: "{app}"; \
    Flags: recursesubdirs createallsubdirs ignoreversion
; WebView2 Evergreen 引导安装器（Win10 缺运行时时补装；已装则跳过）
Source: "assets\MicrosoftEdgeWebview2Setup.exe"; DestDir: "{tmp}"; \
    Flags: deleteafterinstall

[Icons]
Name: "{group}\{#MyAppNameCN}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppNameCN}"; Filename: "{app}\{#MyAppExeName}"; \
    Tasks: desktopicon

[Run]
Filename: "{tmp}\MicrosoftEdgeWebview2Setup.exe"; \
    Parameters: "/install /quiet /norestart"; \
    StatusMsg: "正在安装 WebView2 运行时（首次约需 1-2 分钟）..."; \
    Check: not WebView2Installed; Flags: waituntilterminated
Filename: "{app}\{#MyAppExeName}"; \
    Description: "立即运行 {#MyAppNameCN}"; \
    Flags: nowait postinstall skipifsilent unchecked

[UninstallDelete]
; 卸载时清理应用目录内可能生成的日志/临时文件（用户数据在 %LOCALAPPDATA%，不清理）
Type: filesandordirs; Name: "{app}\data"
Type: filesandordirs; Name: "{app}\_internal\data"

[Code]
const
  WebView2Guid = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';

function WebView2Installed(): Boolean;
begin
  // WebView2 Evergreen Runtime 安装检测（HKLM 64/32 视图 + HKCU per-user）
  Result :=
    RegKeyExists(HKLM, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WebView2Guid) or
    RegKeyExists(HKLM, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WebView2Guid) or
    RegKeyExists(HKCU, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WebView2Guid);
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
end;
