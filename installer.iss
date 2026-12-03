#define AppName "JPOS Data Backup"
#define AppVersion "1.22.0"
#define AppExeName "JPOS_Data_Backup.exe"

[Setup]
AppId={{E68D0F8C-8D37-40E7-B2BA-7A63F2DA86F7}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=JPOS
DefaultDirName={localappdata}\Programs\JPOS Data Backup
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=JPOS_Data_Backup_Setup_{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=assets\jpos_icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
CloseApplications=yes

[Messages]
ConfirmUninstall=Remove JPOS Data Backup? Your backup files, settings, and logs will be kept.

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "dist\installed\JPOS_Data_Backup\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "setup_network_share.bat"; DestDir: "{app}"; Flags: ignoreversion

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "JPOSDataBackup"; ValueData: """{app}\{#AppExeName}"" --background"; Flags: uninsdeletevalue

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
