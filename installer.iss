#define AppName "DATA BACKUPS"
#define AppVersion "1.39.0"
#define AppExeName "JPOS_Data_Backup.exe"

[Setup]
AppId={{E68D0F8C-8D37-40E7-B2BA-7A63F2DA86F7}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=DATA BACKUPS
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
ConfirmUninstall=Remove DATA BACKUPS? Your backup files, settings, and logs will be kept.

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

[Code]
function OpenEvent(dwDesiredAccess: Cardinal; bInheritHandle: LongBool; lpName: String): THandle;
  external 'OpenEventW@kernel32.dll stdcall uninstallonly';
function SignalEvent(hEvent: THandle): LongBool;
  external 'SetEvent@kernel32.dll stdcall uninstallonly';
function CloseEventHandle(hObject: THandle): LongBool;
  external 'CloseHandle@kernel32.dll stdcall uninstallonly';

function CloseBackgroundForUninstall: Boolean;
var
  EventHandle: THandle;
  Attempt: Integer;
begin
  Result := True;
  while CheckForMutexes('Local\JPOSDataBackup.Instance') do begin
    { Keep signalling so an active backup can finish, then close the tray app. }
    for Attempt := 1 to 150 do begin
      EventHandle := OpenEvent($0002, False, 'Local\JPOSDataBackup.Uninstall');
      if EventHandle <> 0 then begin
        SignalEvent(EventHandle);
        CloseEventHandle(EventHandle);
      end;
      Sleep(200);
      if not CheckForMutexes('Local\JPOSDataBackup.Instance') then
        Exit;
    end;
    if UninstallSilent then begin
      Result := False;
      Exit;
    end;
    if MsgBox('DATA BACKUPS is still running. If a backup or update is in progress, let it finish, then click Retry. Otherwise exit DATA BACKUPS from its notification icon and click Retry.', mbInformation, MB_RETRYCANCEL) <> IDRETRY then begin
      Result := False;
      Exit;
    end;
  end;
end;

function InitializeUninstall: Boolean;
begin
  Result := CloseBackgroundForUninstall;
end;
