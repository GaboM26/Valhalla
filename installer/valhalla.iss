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
; The code below asks the user instead, so an entry being edited isn't lost.
CloseApplications=no
SetupIconFile=..\src\valhalla\app\valhalla.ico
UninstallDisplayIcon={app}\Valhalla.exe
WizardStyle=modern
OutputDir=..\dist
OutputBaseFilename=Valhalla-setup

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

; Uninstalling also removes a folder that was there before the first install, if it is empty.
[Dirs]
Name: "{app}"; Flags: uninsalwaysuninstall

; Valhalla.exe must come last: until it is there, nobody can start a half-copied version.
[Files]
Source: "..\dist\Valhalla\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs
Source: "..\dist\Valhalla\Valhalla.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Valhalla"; Filename: "{app}\Valhalla.exe"
Name: "{autodesktop}\Valhalla"; Filename: "{app}\Valhalla.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Valhalla.exe"; Description: "Start Valhalla"; Flags: postinstall nowait skipifsilent

[Code]
var
  OldVersionIsAside: Boolean;

function ProgramPath: String;
begin
  Result := ExpandConstant('{app}\Valhalla.exe');
end;

function LibrariesPath: String;
begin
  Result := ExpandConstant('{app}\_internal');
end;

function AsidePath: String;
begin
  Result := ExpandConstant('{app}\_previous_version');
end;

// Windows doesn't let anyone write to a program that is running.
function ValhallaIsClosed: Boolean;
var
  Stream: TFileStream;
begin
  Result := True;
  if not FileExists(ProgramPath) then
    exit;
  try
    Stream := TFileStream.Create(ProgramPath, fmOpenReadWrite);
    Stream.Free;
  except
    Result := False;
  end;
end;

function UserWantsToRetry: Boolean;
begin
  Result := SuppressibleMsgBox('Valhalla is running or its files are in use. Right-click its icon near the clock, choose Quit, then choose Retry.',
    mbError, MB_RETRYCANCEL, IDCANCEL) = IDRETRY;
end;

procedure PutOldVersionBack;
begin
  if DirExists(AsidePath + '\_internal') then
  begin
    DelTree(LibrariesPath, True, True, True);
    RenameFile(AsidePath + '\_internal', LibrariesPath);
  end;
  if FileExists(AsidePath + '\Valhalla.exe') then
  begin
    DeleteFile(ProgramPath);
    RenameFile(AsidePath + '\Valhalla.exe', ProgramPath);
  end;
  RemoveDir(AsidePath);
end;

// Fails if Valhalla was started after the check, because Windows doesn't move a folder with files in use.
function MoveOldVersionAside: Boolean;
begin
  Result := True;
  if FileExists(ProgramPath) then
  begin
    DelTree(AsidePath, True, True, True);
    Result := CreateDir(AsidePath) and RenameFile(ProgramPath, AsidePath + '\Valhalla.exe')
      and (not DirExists(LibrariesPath) or RenameFile(LibrariesPath, AsidePath + '\_internal'));
    if not Result then
      PutOldVersionBack;
  end
  // An earlier update was cut off, for example by a power cut. The old version is still aside.
  else if FileExists(AsidePath + '\Valhalla.exe') and DirExists(AsidePath + '\_internal') then
    Result := not DirExists(LibrariesPath) or DelTree(LibrariesPath, True, True, True);
  OldVersionIsAside := Result;
end;

procedure ChangePermissions(Arguments: String);
var
  ExitCode: Integer;
begin
  if not Exec(ExpandConstant('{sys}\icacls.exe'), ExpandConstant('"{app}" ') + Arguments, '', SW_HIDE,
    ewWaitUntilTerminated, ExitCode) or (ExitCode <> 0) then
    Log('Could not change folder permissions: ' + Arguments);
end;

// A folder copied here by hand can be writable without admin rights, and the uninstaller runs from it as admin.
// Only the folder itself is changed: icacls would follow links inside it, and the files are replaced anyway.
// A folder the user picked keeps its permissions.
procedure LetOnlyAdminsChangeDefaultFolder;
begin
  if (CompareText(ExpandConstant('{app}'), ExpandConstant('{autopf}\Valhalla')) <> 0)
    or not DirExists(ExpandConstant('{app}')) then
    exit;
  ChangePermissions('/setowner *S-1-5-32-544');
  ChangePermissions('/reset');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  while not ValhallaIsClosed do
    if not UserWantsToRetry then
    begin
      Result := 'Valhalla is still running or its files are in use. Nothing was changed.';
      exit;
    end;
  LetOnlyAdminsChangeDefaultFolder;
  if not MoveOldVersionAside then
    Result := 'The old version could not be moved, so it was kept. Quit Valhalla and try again.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    OldVersionIsAside := False;
    DelTree(AsidePath, True, True, True);
  end;
end;

// Also runs after an error or Cancel, once Setup has removed the files it copied.
procedure DeinitializeSetup;
begin
  if OldVersionIsAside then
    PutOldVersionBack;
end;

function InitializeUninstall: Boolean;
begin
  while not ValhallaIsClosed do
    if not UserWantsToRetry then
    begin
      Result := False;
      exit;
    end;
  Result := True;
end;
