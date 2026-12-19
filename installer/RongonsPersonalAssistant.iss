; Installer for Rongon's Personal Assistant.
; The AppId never changes, so every new installer UPDATES the existing install in place.
; User data (settings, memory, voices, models) lives in %LOCALAPPDATA%\RongonsPersonalAssistant
; and is never touched by install, update or uninstall.

#ifndef MyAppVersion
  #define MyAppVersion "1.1.0"
#endif
#define MyAppName "Rongon's Personal Assistant"
#define MyAppExe "RongonsPersonalAssistant.exe"

[Setup]
AppId={{6F2B8C1E-4D7A-4E2B-9C33-52A8F1D0B7E4}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} v{#MyAppVersion}
AppPublisher=Shoumik Zaman Rongon
VersionInfoVersion={#MyAppVersion}
DefaultDirName={localappdata}\Programs\RongonsPersonalAssistant
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
OutputDir=..\dist-installer
OutputBaseFilename=RongonsPersonalAssistant-Setup-v{#MyAppVersion}
SetupIconFile=..\desktop\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\RongonsPersonalAssistant\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\desktop\chrome-extension\*"; DestDir: "{app}\chrome-extension"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; remove old program files before copying the new version (user data is elsewhere)
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\RongonsPersonalAssistant"; ValueType: string; ValueName: "Version"; ValueData: "{#MyAppVersion}"; Flags: uninsdeletekey

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Start {#MyAppName}"; Flags: nowait postinstall skipifsilent

[Code]
function VersionToInt(V: String): Int64;
var
  I, Part, Count: Integer;
  S: String;
begin
  Result := 0; Count := 0; S := V + '.';
  Part := 0;
  for I := 1 to Length(S) do
  begin
    if S[I] = '.' then
    begin
      Result := Result * 10000 + Part; Part := 0; Count := Count + 1;
    end
    else if (S[I] >= '0') and (S[I] <= '9') then
      Part := Part * 10 + (Ord(S[I]) - Ord('0'));
  end;
  while Count < 3 do begin Result := Result * 10000; Count := Count + 1; end;
end;

function InitializeSetup(): Boolean;
var
  Installed: String;
begin
  Result := True;
  if RegQueryStringValue(HKCU, 'Software\RongonsPersonalAssistant', 'Version', Installed) then
    if VersionToInt(Installed) > VersionToInt('{#MyAppVersion}') then
      Result := MsgBox('A newer version (v' + Installed + ') is already installed.' + #13#10 +
                       'Install the older v{#MyAppVersion} anyway?', mbConfirmation, MB_YESNO) = IDYES;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    if MsgBox('Also delete your data (settings, Memory, voices, models)?' + #13#10 +
              'Choose No to keep it for a future install.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      DelTree(ExpandConstant('{localappdata}\RongonsPersonalAssistant'), True, True, True);
end;
