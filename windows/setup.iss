; The setup file for Windows, for the current user only: no administrator rights needed. Made by pack.py.
#define Name "Turmo Screen"
#define Site "https://github.com/CyberDemon73/turmo-screen"

[Setup]
AppId={{6B0E3B6C-4E0F-4C53-9C1B-7B0D2F5A9E41}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
AppPublisher={#Name}
AppPublisherURL={#Site}
AppSupportURL={#Site}/issues
VersionInfoVersion={#Version}
PrivilegesRequired=lowest
DefaultDirName={autopf}\{#Name}
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
SetupIconFile=..\build\icon.ico
UninstallDisplayIcon={app}\TurmoScreen.exe
UninstallDisplayName={#Name}
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
; an older version may still be running in the tray, where it ignores a polite request to close
CloseApplications=force
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[InstallDelete]
; no leftovers of the version before
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\TurmoScreen\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\TurmoScreen.exe"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\TurmoScreen.exe"; Tasks: desktopicon

[Registry]
; "Start at login" (turmoscreen/autostart.py) must not outlive the app
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "TurmoScreen"; Flags: dontcreatekey uninsdeletevalue

[Run]
Filename: "{app}\TurmoScreen.exe"; Description: "{cm:LaunchProgram,{#Name}}"; Flags: nowait postinstall skipifsilent
