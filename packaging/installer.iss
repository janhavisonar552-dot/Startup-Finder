; Inno Setup script for Startup Finder. Build with packaging/build.ps1.
; Per-user install: no admin prompt, nothing added to Windows startup.

#define AppName "Startup Finder"
#define AppVersion "1.0.0"
#define AppExe "StartupFinder.exe"

[Setup]
AppId={{6E7A2B1C-4F0B-4C8E-9A57-3B1D2E8C5F40}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppName}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=StartupFinder-Setup
SetupIconFile=..\app\ui\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Files]
Source: "..\dist\StartupFinder\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Open {#AppName} now"; Flags: nowait postinstall skipifsilent

[Messages]
FinishedLabel=Startup Finder is installed. It runs only when you open it.%n%nYour startups, sign-ins and settings are kept in %LOCALAPPDATA%\Startup Finder. Uninstalling leaves that folder, so delete it yourself if you want them gone.
