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
ChangesEnvironment=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式 (Create Desktop Shortcut)"; GroupDescription: "快捷方式与启动:"
Name: "autostart"; Description: "开机自动启动 Context Vault 托盘服务 (Start with Windows)"; GroupDescription: "快捷方式与启动:"

[InstallDelete]
; 底座覆盖升级时刷新 _internal 运行时，保留用户已有 app\versions 槽位与 ~/.context-vault/vault 数据
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\ContextVault.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SourceDir}\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Context Vault"; Filename: "{app}\ContextVault.exe"; IconFilename: "{app}\ContextVault.exe"
Name: "{autodesktop}\Context Vault"; Filename: "{app}\ContextVault.exe"; IconFilename: "{app}\ContextVault.exe"; Tasks: desktopicon

[Registry]
; 与 desktop/tray_app.py 的 RUN_KEY / APP_NAME 一致；开机自启默认 --minimized 静默驻留托盘
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "ContextVault"; ValueData: """{app}\ContextVault.exe"" --minimized"; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{app}\ContextVault.exe"; Description: "立即打开 Context Vault 桌面应用"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 卸载时清理热更新产生的版本槽位缓存，绝不删除 %USERPROFILE%\.context-vault\vault 数据
Type: filesandordirs; Name: "{app}\app"
