#ifndef AppVersion
  #define AppVersion "2.0.0"
#endif

[Setup]
; Never change AppId: it is how a new installer finds the copy an earlier one installed.
AppId={{6C1E2C0B-6C55-4B7E-9C39-0C8D6B0D5E57}
AppName=Valhalla
AppVersion={#AppVersion}
AppPublisher=Valhalla
; Also where a copy extracted by hand is expected, so the first install replaces it.
DefaultDirName={autopf}\Valhalla
DirExistsWarning=no
DisableProgramGroupPage=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; ValhallaIsClosed asks the user instead, so an entry being edited isn't lost.
CloseApplications=no
SetupIconFile=..\src\valhalla\app\valhalla.ico
UninstallDisplayIcon={app}\Valhalla.exe
WizardStyle=modern
SourceDir=.
OutputDir=..\dist
OutputBaseFilename=Valhalla-setup

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

; Libraries that a new version no longer uses must not stay behind.
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"; Check: ValhallaIsInstalled

[Files]
Source: "..\dist\Valhalla\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autoprograms}\Valhalla"; Filename: "{app}\Valhalla.exe"
Name: "{autodesktop}\Valhalla"; Filename: "{app}\Valhalla.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Valhalla.exe"; Description: "Start Valhalla"; Flags: postinstall nowait skipifsilent

[Code]
function ValhallaIsInstalled: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\Valhalla.exe'));
end;

// Windows doesn't let anyone write to a program that is running.
function CanReplaceValhalla: Boolean;
var
  Stream: TFileStream;
begin
  Result := True;
  if not ValhallaIsInstalled then
    exit;
  try
    Stream := TFileStream.Create(ExpandConstant('{app}\Valhalla.exe'), fmOpenReadWrite);
    Stream.Free;
  except
    Result := False;
  end;
end;

function ValhallaIsClosed: Boolean;
begin
  Result := CanReplaceValhalla;
  while not Result do
  begin
    if SuppressibleMsgBox('Valhalla is running. Right-click its icon near the clock, choose Quit, then choose Retry.',
      mbError, MB_RETRYCANCEL, IDCANCEL) <> IDRETRY then
      exit;
    Result := CanReplaceValhalla;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  if not ValhallaIsClosed then
    Result := 'Valhalla is still running. Nothing was changed.';
end;

function InitializeUninstall: Boolean;
begin
  Result := ValhallaIsClosed;
end;
