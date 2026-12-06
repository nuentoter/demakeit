#define AppName "DemakeIt Studio"
#define AppExe "DemakeItStudio.exe"

[Setup]
AppId=DemakeItStudio
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=DemakeIt
AppPublisherURL=https://github.com/nuentoter/demakeit
DefaultDirName={localappdata}\Programs\DemakeIt Studio
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
PrivilegesRequired=lowest
OutputBaseFilename=DemakeItStudio-Windows-x64-Setup
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#AppExe}
CloseApplications=yes

[Files]
Source: "{#Bundle}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; Parameters: "--open"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"

[Run]
Filename: "{app}\{#AppExe}"; Parameters: "--open"; Description: "Open DemakeIt Studio"; Flags: nowait postinstall skipifsilent
