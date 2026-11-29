; Pass /DAppName=FansCut /DAppVersion=0.1.6 /DAppBranch=main
;      /DSourceDir=... /DOutputDir=... /DAppId=... /DLauncher=FansCut.bat
#ifndef AppName
  #define AppName "FansCut"
#endif
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef AppBranch
  #define AppBranch "main"
#endif
#ifndef SourceDir
  #define SourceDir "."
#endif
#ifndef OutputDir
  #define OutputDir "."
#endif
#ifndef AppId
  #define AppId "{2c5575b8-30aa-43e0-99d0-89fc3fa64f81}"
#endif
#ifndef Launcher
  #define Launcher "FansCut.bat"
#endif

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=jhd3197
AppPublisherURL=https://github.com/jhd3197/FansCut
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir={#OutputDir}
OutputBaseFilename={#AppName}.{#AppBranch}.{#AppVersion}.win-x64-installer
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\{#Launcher}
LicenseFile={#SourceDir}\LICENSE.txt

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#Launcher}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#Launcher}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Launcher}"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent
