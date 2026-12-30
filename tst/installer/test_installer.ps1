# Installs and removes Valhalla for real and writes a stand-in vault, so it only runs on GitHub's throwaway machines.
$ErrorActionPreference = "Stop"
if ($env:GITHUB_ACTIONS -ne "true" -or $env:RUNNER_ENVIRONMENT -ne "github-hosted") {
    throw "This test only runs on GitHub's machines. It would replace your Valhalla."
}
$setup = "dist/Valhalla-setup.exe"
$quiet = "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
$default = "$env:ProgramFiles\Valhalla"
$custom = "C:\Custom folder\Valhalla"
$vault = "$env:LOCALAPPDATA\Valhalla\vault.db"
foreach ($path in $vault, $default, $custom) {
    if (Test-Path $path) { throw "$path already exists. Nothing was changed." }
}

function Check($condition, $what) {
    if (-not $condition) { throw "Failed: $what" }
    Write-Host "ok: $what"
}

function Run($program, $arguments) {
    (Start-Process $program -ArgumentList $arguments -Wait -PassThru).ExitCode
}

New-Item -ItemType Directory -Force (Split-Path $vault) | Out-Null
New-Item $vault -Value "stand-in for a vault" | Out-Null

# A copy extracted by hand, with a library the new version doesn't have.
Copy-Item -Recurse dist/Valhalla $default
Set-Content "$default\Valhalla.exe" "old version"
Set-Content "$default\_internal\stale.dll" "old library"
icacls $default /grant "*S-1-5-32-545:(OI)(CI)F" /T /Q | Out-Null
Check ($LASTEXITCODE -eq 0) "folder starts out writable by all users"
icacls $default /setowner $env:USERNAME /T /Q | Out-Null
Check ((Get-Acl $default).Owner -like "*\$env:USERNAME") "folder starts out owned by a user"
Check ((Run $setup $quiet) -eq 0) "installs over a copy extracted by hand"
Check ((Get-FileHash "$default\Valhalla.exe").Hash -eq (Get-FileHash dist/Valhalla/Valhalla.exe).Hash) "replaces the program"
Check (-not (Test-Path "$default\_internal\stale.dll")) "removes old libraries"
foreach ($path in $default, "$default\Valhalla.exe", "$default\unins000.exe", "$default\_internal") {
    $writable = (Get-Acl $path).Access | Where-Object {
        $_.IdentityReference -eq "BUILTIN\Users" -and $_.FileSystemRights -band [Security.AccessControl.FileSystemRights]::WriteData }
    Check (-not $writable) "only admins can change $path"
    Check ((Get-Acl $path).Owner -eq "BUILTIN\Administrators") "admins own $path"
}
Check ((Run "$default\Valhalla.exe" "--smoke-test") -eq 0) "installed app works"

$app = Start-Process "$default\Valhalla.exe" -ArgumentList "--vault", "$env:TEMP\running.db" -PassThru
Start-Sleep 5
Check (-not $app.HasExited) "app is running"
Set-Content "$default\_internal\untouched.txt" "still here"
Check ((Run $setup $quiet) -eq 7) "refuses to install while the app runs"
Check (Test-Path "$default\_internal\untouched.txt") "leaves the running copy alone"
Remove-Item "$default\_internal\untouched.txt"
Check ((Run "$default\unins000.exe" $quiet) -ne 0) "refuses to uninstall while the app runs"
Check (Test-Path "$default\Valhalla.exe") "running copy is still installed"

# What the app does when the user clicks Check for updates.
$update = Start-Process $setup -ArgumentList "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/relaunch=1" -PassThru
$mutex = $null
foreach ($attempt in 1..50) {
    if ([Threading.Mutex]::TryOpenExisting("ValhallaSetupStarted", [ref]$mutex)) { break }
    Start-Sleep -Milliseconds 200
}
Check $mutex "tells the app that it started"
$mutex.Dispose()
Start-Sleep 2
Check (-not $update.HasExited) "waits for the app to quit"
Stop-Process $app
$app.WaitForExit()
Check $update.WaitForExit(120000) "update finishes"
Check ($update.ExitCode -eq 0) "update succeeds"
Start-Sleep 5
$relaunched = Get-Process Valhalla
Check ($relaunched.Path -eq "$default\Valhalla.exe") "starts the new version"
Stop-Process $relaunched
$relaunched.WaitForExit()

$aside = "$default\_previous_version"
Set-Content "$default\_internal\old.txt" "old version"
$failing = "dist/Valhalla-setup-failing.exe"
Check ((Run $failing $quiet) -in 4, 5) "reports a failed update"
Check (Test-Path "$default\_internal\old.txt") "puts the old version back"
Check ((Run "$default\Valhalla.exe" "--smoke-test") -eq 0) "old version still works"
Check (-not (Test-Path $aside)) "failed update leaves nothing aside"

# A leftover that can't be deleted must never replace the installed version.
New-Item -ItemType Directory "$aside\_internal" | Out-Null
$lock = [IO.File]::Open("$aside\_internal\locked.dll", "Create", "ReadWrite", "None")
Set-Content "$aside\Valhalla.exe" "much older version"
Check ((Run $setup $quiet) -eq 7) "refuses when a leftover is locked"
Check (Test-Path "$default\_internal\old.txt") "keeps the installed libraries"
Check ((Run "$default\Valhalla.exe" "--smoke-test") -eq 0) "installed version still works"
$lock.Close()
Check ((Run $setup $quiet) -eq 0) "updates once the leftover is free"
Check (-not (Test-Path $aside)) "cleans up the leftover"

# Antivirus holding a new file while Setup tries to put the old version back.
$release = "$env:TEMP\release-lock"
$antivirus = Start-Job -ArgumentList "$default\_internal\new.txt", $release {
    param($file, $release)
    while (-not $held) { try { $held = [IO.File]::Open($file, "Open", "Read", "None") } catch { Start-Sleep -Milliseconds 5 } }
    while (-not (Test-Path $release)) { Start-Sleep -Milliseconds 100 }
    $held.Close()
}
while ($antivirus.State -ne "Running") { Start-Sleep -Milliseconds 100 }
Start-Sleep 3
Set-Content "$default\_internal\old.txt" "old version"
Check ((Run $failing $quiet) -in 4, 5) "reports a failed update with a locked file"
Check (-not (Test-Path "$default\Valhalla.exe")) "never mixes old and new files"
Check ((Test-Path "$aside\Valhalla.exe") -and (Test-Path "$aside\_internal\old.txt")) "keeps the whole old version aside"
Set-Content $release ""
Wait-Job $antivirus -Timeout 30 | Out-Null
Check ((Run $failing $quiet) -in 4, 5) "reports a second failed update"
Check (Test-Path "$default\_internal\old.txt") "puts the old version back the second time"
Check ((Run "$default\Valhalla.exe" "--smoke-test") -eq 0) "old version works after two failed updates"

# A power cut between moving the program and its libraries.
New-Item -ItemType Directory $aside | Out-Null
Move-Item "$default\Valhalla.exe" $aside
Check ((Run $setup $quiet) -eq 0) "recovers when only the program was moved"
Check (-not (Test-Path "$default\_internal\old.txt")) "leaves no old libraries behind"

# What a power cut halfway through copying leaves behind.
New-Item -ItemType Directory $aside | Out-Null
Move-Item "$default\Valhalla.exe", "$default\_internal" $aside
New-Item -ItemType Directory "$default\_internal" | Out-Null
Set-Content "$default\_internal\half.dll" "half copied"
Check ((Run $setup $quiet) -eq 0) "recovers from an update that was cut off"
Check ((Run "$default\Valhalla.exe" "--smoke-test") -eq 0) "recovered app works"
Check (-not (Test-Path "$default\_internal\half.dll")) "removes half-copied files"
Check (-not (Test-Path $aside)) "removes the old version when done"

Check ((Run "$default\unins000.exe" $quiet) -eq 0) "uninstalls"
if (Test-Path $default) { Get-ChildItem -Recurse -Force $default | ForEach-Object { Write-Host "left behind: $_" } }
Check (-not (Test-Path $default)) "uninstall leaves nothing behind"

Check ((Run $setup ($quiet + "/DIR=`"$custom`"")) -eq 0) "installs to another folder"
Remove-Item "$custom\Valhalla.exe"
Check ((Run $setup $quiet) -eq 0) "updates without being told the folder"
Check (Test-Path "$custom\Valhalla.exe") "finds the folder used last time"
Check (-not (Test-Path $default)) "makes no second copy"
Check ((Run "$custom\unins000.exe" $quiet) -eq 0) "uninstalls from another folder"

Check ((Get-Content $vault) -eq "stand-in for a vault") "never touches the vault"
