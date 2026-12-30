#ifndef AppVersion
  #define AppVersion "0.0.0"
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

; Only there if an update could not clean up after itself.
[UninstallDelete]
Type: filesandordirs; Name: "{app}\_previous_version"

[Icons]
Name: "{autoprograms}\Valhalla"; Filename: "{app}\Valhalla.exe"
Name: "{autodesktop}\Valhalla"; Filename: "{app}\Valhalla.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Valhalla.exe"; Description: "Start Valhalla"; Flags: postinstall nowait skipifsilent
Filename: "{app}\Valhalla.exe"; Flags: nowait runasoriginaluser; Check: StartedByValhalla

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

// src/valhalla/app/windows_installer.py passes this when the user updates from the app.
function StartedByValhalla: Boolean;
begin
  Result := ExpandConstant('{param:relaunch|0}') = '1';
end;

// Tells the app that the admin prompt was accepted, so it can quit.
function InitializeSetup: Boolean;
begin
  CreateMutex('ValhallaSetupStarted');
  Result := True;
end;

procedure GiveValhallaTimeToQuit;
var
  Attempt: Integer;
begin
  for Attempt := 1 to 20 do
    if not ValhallaIsClosed then
      Sleep(500);
end;

function UserWantsToRetry: Boolean;
begin
  Result := SuppressibleMsgBox('Valhalla is running or its files are in use. Right-click its icon near the clock, choose Quit, then choose Retry.',
    mbError, MB_RETRYCANCEL, IDCANCEL) = IDRETRY;
end;

// Restores the program last. If that isn't possible, the next run recovers from what is still aside.
function TryToPutOldVersionBack: Boolean;
begin
  Result := True;
  if FileExists(AsidePath + '\Valhalla.exe') then
  begin
    Result := not FileExists(ProgramPath) or DeleteFile(ProgramPath);
    if Result and DirExists(AsidePath + '\_internal') then
      Result := (not DirExists(LibrariesPath) or DelTree(LibrariesPath, True, True, True))
        and RenameFile(AsidePath + '\_internal', LibrariesPath);
    Result := Result and RenameFile(AsidePath + '\Valhalla.exe', ProgramPath);
  end;
  if Result then
    RemoveDir(AsidePath);
end;

// Antivirus programs often hold new files for a moment.
procedure PutOldVersionBack;
var
  Attempt: Integer;
begin
  for Attempt := 1 to 10 do
  begin
    if TryToPutOldVersionBack then
      exit;
    Sleep(500);
  end;
  SuppressibleMsgBox('The old version could not be put back because its files are in use. Your vault is safe. Run this installer again to repair Valhalla.',
    mbError, MB_OK, IDOK);
end;

// Fails if Valhalla was started after the check, because Windows doesn't move a folder with files in use.
function MoveOldVersionAside: Boolean;
begin
  Result := True;
  if FileExists(ProgramPath) then
  begin
    DelTree(AsidePath, True, True, True);
    // What is left in there is older than the installed version, so it must not be put back.
    if DirExists(AsidePath) then
    begin
      Result := False;
      exit;
    end;
    Result := CreateDir(AsidePath) and RenameFile(ProgramPath, AsidePath + '\Valhalla.exe')
      and (not DirExists(LibrariesPath) or RenameFile(LibrariesPath, AsidePath + '\_internal'));
    if not Result then
      PutOldVersionBack;
  end
  // An earlier update was cut off, for example by a power cut. The old version is still aside.
  else if FileExists(AsidePath + '\Valhalla.exe') and DirExists(LibrariesPath) then
  begin
    if DirExists(AsidePath + '\_internal') then
      Result := DelTree(LibrariesPath, True, True, True)
    else
      Result := RenameFile(LibrariesPath, AsidePath + '\_internal');
  end;
  OldVersionIsAside := Result;
end;

function ChangePermissions(Arguments: String): Boolean;
var
  ExitCode: Integer;
begin
  Result := Exec(ExpandConstant('{sys}\icacls.exe'), ExpandConstant('"{app}" ') + Arguments, '', SW_HIDE,
    ewWaitUntilTerminated, ExitCode) and (ExitCode = 0);
end;

// A folder copied here by hand can be writable without admin rights, and the uninstaller runs from it as admin.
// Only the folder itself is changed: icacls would follow links inside it, and the files are replaced anyway.
// A folder the user picked keeps its permissions.
function LetOnlyAdminsChangeDefaultFolder: Boolean;
begin
  Result := True;
  if (CompareText(ExpandConstant('{app}'), ExpandConstant('{autopf}\Valhalla')) <> 0)
    or not DirExists(ExpandConstant('{app}')) then
    exit;
  Result := ChangePermissions('/setowner *S-1-5-32-544') and ChangePermissions('/reset');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  if StartedByValhalla then
    GiveValhallaTimeToQuit;
  while not ValhallaIsClosed do
    if not UserWantsToRetry then
    begin
      Result := 'Valhalla is still running or its files are in use. Nothing was changed.';
      exit;
    end;
  if not LetOnlyAdminsChangeDefaultFolder then
    Result := 'Setup could not protect the Valhalla folder from changes by other programs. Nothing was installed.'
  else if not MoveOldVersionAside then
    Result := 'Some Valhalla files are in use, so nothing was installed. Quit Valhalla or restart Windows, then try again.';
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
