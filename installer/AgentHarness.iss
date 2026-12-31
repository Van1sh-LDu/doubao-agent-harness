; 豆包的 Agent 实时旁路输入工具 · Windows 安装包脚本（Inno Setup 6）
; 编译：powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_installer.ps1

#ifndef ProjectRoot
  #define ProjectRoot ".."
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

#define MyAppName "豆包的 Agent 实时旁路输入工具"
#define MyAppShortName "Agent Harness"
#define MyAppPublisher "Van1sh-LDu"
#define MyAppExeName "实时 agent 旁路输入工具.exe"
#define MyAppPollerName "side_agent_poll.exe"

[Setup]
AppId={{7B6D2F6A-9C3E-4D4F-8A7B-2E1F5C9D4A63}
AppName={#MyAppName}
AppVerName={#MyAppName}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\AgentHarness
DefaultGroupName={#MyAppShortName}
DisableProgramGroupPage=yes
LicenseFile={#ProjectRoot}\LICENSE
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename=AgentHarness-Setup-win64
SetupIconFile={#ProjectRoot}\app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
VersionInfoProductName={#MyAppName}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} 安装程序
SetupLogging=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#ProjectRoot}\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectRoot}\{#MyAppPollerName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectRoot}\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectRoot}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectRoot}\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#ProjectRoot}\CONTRIBUTING.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "{#ProjectRoot}\SECURITY.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "{#ProjectRoot}\CODE_OF_CONDUCT.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "{#ProjectRoot}\CHANGELOG.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "{#ProjectRoot}\docs\HOW_IT_WORKS.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "{#ProjectRoot}\docs\SKILL_CREDITS.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "{#ProjectRoot}\docs\licenses\Apache-2.0.txt"; DestDir: "{app}\docs\licenses"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\side_skills"
Type: files; Name: "{app}\WinRtSpeech.exe"
Type: files; Name: "{app}\app_icon.ico"
