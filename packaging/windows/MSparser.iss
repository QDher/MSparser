; Inno Setup script of the Windows installer. Compiled by the build workflow:
;   ISCC.exe /DAppVersion=1.7 packaging\windows\MSparser.iss
; after "pyinstaller packaging\msparser.spec" and "python packaging\make_icon.py build\icon".
; Installs for the current user only (no administrator rights), in
; %LOCALAPPDATA%\Programs\MSparser, with a Start-menu entry, an optional desktop
; icon and an uninstaller (Settings > Apps).
#ifndef AppVersion
  #define AppVersion "dev"
#endif
#ifndef OutName
  #define OutName "MSparser-Setup-windows-x64-" + AppVersion
#endif

[Setup]
AppId={{6F1C8A52-3D7E-4B9A-9E21-5C4B7D8E2A10}
AppName=MSparser
AppVersion={#AppVersion}
AppPublisher=QDher
AppPublisherURL=https://github.com/QDher/MSparser
DefaultDirName={autopf}\MSparser
DefaultGroupName=MSparser
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\..\dist\release
OutputBaseFilename={#OutName}
SetupIconFile=..\..\build\icon\msparser.ico
UninstallDisplayIcon={app}\MSparser.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; libraries of the previous version; a converter folder placed in {app} is kept
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\..\dist\MSparser\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\MSparser"; Filename: "{app}\MSparser.exe"
Name: "{autodesktop}\MSparser"; Filename: "{app}\MSparser.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\MSparser.exe"; Description: "{cm:LaunchProgram,MSparser}"; Flags: nowait postinstall skipifsilent
