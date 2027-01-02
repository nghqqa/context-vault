; Context Vault — Inno Setup 6 免管理员安装脚本 (方案 A: 固定底座 + 业务包热更新)
; 编译方式: ISCC.exe /DMyAppVersion=0.22.0 /DSourceDir=... /DOutputDir=... desktop/installer.iss

#ifndef MyAppVersion
  #define MyAppVersion "0.21.11"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\ContextVault-runtime\ContextVault"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif
#ifndef IconFile
  #define IconFile "assets\icon.ico"
#endif

[Setup]
AppId={{B8A9C7E2-4F5A-4B8D-9C6E-1F2E3D4C5B6A}
AppName=Context Vault
AppVersion={#MyAppVersion}
AppVerName=Context Vault v{#MyAppVersion}
AppPublisher=NGHQQA
AppPublisherURL=https://vault.nghqqa.cn/
AppSupportURL=https://github.com/nghqqa/context-vault/issues
AppUpdatesURL=https://github.com/nghqqa/context-vault/releases
DefaultDirName={localappdata}\ContextVault
DefaultGroupName=Context Vault
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir={#OutputDir}
OutputBaseFilename=ContextVault-Setup-v{#MyAppVersion}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\ContextVault.exe
UninstallDisplayName=Context Vault
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
CloseApplicationsFilter=ContextVault.exe
RestartApplications=yes
ChangesEnvironment=yes

[Languages]
#ifexist "compiler:Languages\ChineseSimplified.isl"
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式 / Create Desktop Shortcut"; GroupDescription: "快捷方式与启动 / Shortcuts & Startup:"
Name: "autostart"; Description: "开机静默常驻托盘（可选，开启后台持续同步） / Start minimized with Windows (Optional background sync)"; GroupDescription: "快捷方式与启动 / Shortcuts & Startup:"; Flags: unchecked
Name: "addpath"; Description: "将 cv 命令行工具加入当前用户 PATH / Add cv CLI to user PATH"; GroupDescription: "快捷方式与启动 / Shortcuts & Startup:"

[InstallDelete]
; 底座覆盖升级时刷新 _internal 运行时，保留用户已有 app\versions 槽位与 ~/.context-vault/vault 数据
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\ContextVault.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\bin\*"; DestDir: "{app}\bin"; Flags: ignoreversion recursesubdirs createallsubdirs skipifsourcedoesntexist

[Icons]
Name: "{autoprograms}\Context Vault"; Filename: "{app}\ContextVault.exe"; IconFilename: "{app}\ContextVault.exe"
Name: "{autodesktop}\Context Vault"; Filename: "{app}\ContextVault.exe"; IconFilename: "{app}\ContextVault.exe"; Tasks: desktopicon

[Registry]
; 与 desktop/tray_app.py 的 RUN_KEY / APP_NAME 一致；开机自启默认 --minimized 静默驻留托盘
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "ContextVault"; ValueData: """{app}\ContextVault.exe"" --minimized"; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\ContextVault.exe"; Description: "立即打开 Context Vault / Launch Context Vault"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 卸载时清理热更新产生的版本槽位缓存与 CLI 垫片，绝不删除 %USERPROFILE%\.context-vault\vault 数据
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{app}\bin"

[Code]
procedure EnvAddPath(PathToAdd: string);
var
  Paths: string;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Paths) then
    Paths := '';
  if Pos(';' + Uppercase(PathToAdd) + ';', ';' + Uppercase(Paths) + ';') > 0 then
    exit;
  if (Length(Paths) > 0) and (Paths[Length(Paths)] <> ';') then
    Paths := Paths + ';';
  Paths := Paths + PathToAdd;
  RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Paths);
end;

procedure EnvRemovePath(PathToRemove: string);
var
  Paths: string;
  P: Integer;
begin
  if not RegQueryStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Paths) then
    exit;
  P := Pos(';' + Uppercase(PathToRemove) + ';', ';' + Uppercase(Paths) + ';');
  if P = 0 then
    exit;
  if (P = 1) and (Length(Paths) = Length(PathToRemove)) then
    Paths := ''
  else if P = 1 then
    Delete(Paths, 1, Length(PathToRemove) + 1)
  else
    Delete(Paths, P - 1, Length(PathToRemove) + 1);
  RegWriteExpandStringValue(HKEY_CURRENT_USER, 'Environment', 'Path', Paths);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addpath') then
    EnvAddPath(ExpandConstant('{app}\bin'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    EnvRemovePath(ExpandConstant('{app}\bin'));
end;
