; Oh EcoFin Agent — Windows 安装包（Inno Setup 7）
; 编译：ISCC.exe installer\windows\oh-ecofin-agent.iss
; 产物：installer\windows\out\OhEcoFinAgent-Setup-1.1.5.exe
;
; 打包内容：desktop\dist\finagent（PyInstaller onedir，含 backend + frontend/dist
; + 冻结卡带 + 迷你目录 seed + WebView2 引导安装器）。
; 数据目录：安装态由 desktop/main.py 指向 %LOCALAPPDATA%\OhEcoFinAgent\data，
; 卸载不带走用户数据（交互式卸载时可选删除，见 [Code] InitializeUninstall）。
;
; 应用内更新（v1.1.5）：程序内更新器下载并校验安装包后，以
;   /SILENT /SUPPRESSMSGBOXES /NORESTART /CLOSEAPPLICATIONS /NORESTARTAPPLICATIONS /UPDATERESTART=1
;   调起本安装器（UAC 授权由系统弹出）；[Code] 读取 UPDATERESTART，装完后以原用户身份重启应用。
;   AppId / PrivilegesRequired=admin / {autopf} 不可更改——原位覆盖升级依赖它们。

#define MyAppName "Oh EcoFin Agent"
#define MyAppNameCN "哦经金智能体"
#define MyAppVersion "1.1.5"
#define MyAppExeName "finagent.exe"
#define MyAppId "{8E4F2A90-3D6C-4B7A-9E1F-2C5A7D8B9C01}"

[Setup]
AppId={{#MyAppId}
AppName={#MyAppName} {#MyAppNameCN}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppNameCN} {#MyAppVersion}
AppPublisher=ClassTechStar
AppPublisherURL=https://github.com/ClassTechStar/Oh-EcoFin-Agent
AppSupportURL=https://github.com/ClassTechStar/Oh-EcoFin-Agent/issues
AppUpdatesURL=https://github.com/ClassTechStar/Oh-EcoFin-Agent/releases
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
; 安装包文件的版本资源（资源管理器「详细信息」/ 任务管理器显示）
VersionInfoVersion={#MyAppVersion}
VersionInfoProductVersion={#MyAppVersion}
VersionInfoCompany=ClassTechStar
VersionInfoDescription={#MyAppNameCN} 安装程序
VersionInfoProductName={#MyAppName} {#MyAppNameCN}
VersionInfoProductTextVersion={#MyAppVersion}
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
    WorkingDir: "{app}"; \
    Description: "立即运行 {#MyAppNameCN}"; \
    Flags: nowait postinstall skipifsilent unchecked
; 应用内更新：更新器带 /UPDATERESTART=1 调起，装完后以原用户（非管理员）身份重新拉起应用。
; 不加 skipifsilent（静默更新时必须执行）；/NORESTARTAPPLICATIONS 已关闭 Restart Manager 的自动重启。
Filename: "{app}\{#MyAppExeName}"; \
    WorkingDir: "{app}"; \
    Flags: nowait runasoriginaluser; \
    Check: IsUpdateRestart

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

function IsUpdateRestart(): Boolean;
begin
  // 程序内更新器调起本安装器时带 /UPDATERESTART=1；普通安装（含 IT 批量静默安装）不受影响
  Result := ExpandConstant('{param:UPDATERESTART|0}') = '1';
end;

function InitializeSetup(): Boolean;
begin
  Result := True;
end;

function InitializeUninstall(): Boolean;
var
  DataDir: string;
begin
  Result := True;
  // 卸载可选清理用户数据：静默卸载一律保留；交互式卸载才询问，且默认按钮为「否」（保留）
  DataDir := ExpandConstant('{localappdata}\OhEcoFinAgent');
  if (not UninstallSilent) and DirExists(DataDir) then
    if MsgBox('是否同时删除用户数据？' + #13#10 + #13#10 +
              DataDir + #13#10 + #13#10 +
              '包含会话记录、数据集、报告、加密保存的 API 密钥与日志。' + #13#10 +
              '选择「否」可保留数据，以后重新安装后可继续使用。',
              mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(DataDir, True, True, True);
end;
