# Installs and removes programs in Program Files. Only for a throwaway machine such as CI.
$ErrorActionPreference = "Stop"
$setup = "dist/Valhalla-setup.exe"
$quiet = "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
$default = "$env:ProgramFiles\Valhalla"
$custom = "C:\Custom folder\Valhalla"
$vault = "$env:LOCALAPPDATA\Valhalla\vault.db"

function Check($condition, $what) {
    if (-not $condition) { throw "Failed: $what" }
    Write-Host "ok: $what"
}

function Run($program, $arguments) {
    (Start-Process $program -ArgumentList $arguments -Wait -PassThru).ExitCode
}

New-Item -ItemType Directory -Force (Split-Path $vault) | Out-Null
Set-Content $vault "stand-in for a vault"

# A copy extracted by hand, with a library the new version doesn't have.
Copy-Item -Recurse dist/Valhalla $default
Set-Content "$default\Valhalla.exe" "old version"
Set-Content "$default\_internal\stale.dll" "old library"
Check ((Run $setup $quiet) -eq 0) "installs over a copy extracted by hand"
Check ((Get-FileHash "$default\Valhalla.exe").Hash -eq (Get-FileHash dist/Valhalla/Valhalla.exe).Hash) "replaces the program"
Check (-not (Test-Path "$default\_internal\stale.dll")) "removes old libraries"
Check ((Run "$default\Valhalla.exe" "--smoke-test") -eq 0) "installed app works"

$app = Start-Process "$default\Valhalla.exe" -ArgumentList "--vault", "$env:TEMP\running.db" -PassThru
Start-Sleep 5
Check (-not $app.HasExited) "app is running"
Set-Content "$default\_internal\untouched.txt" "still here"
Check ((Run $setup $quiet) -eq 7) "refuses to install while the app runs"
Check (Test-Path "$default\_internal\untouched.txt") "leaves the running copy alone"
Check ((Run "$default\unins000.exe" $quiet) -ne 0) "refuses to uninstall while the app runs"
Check (Test-Path "$default\Valhalla.exe") "running copy is still installed"
Stop-Process $app
$app.WaitForExit()

Check ((Run "$default\unins000.exe" $quiet) -eq 0) "uninstalls"
Check (-not (Test-Path "$default\Valhalla.exe")) "uninstall removes the program"

Check ((Run $setup ($quiet + "/DIR=`"$custom`"")) -eq 0) "installs to another folder"
Remove-Item "$custom\Valhalla.exe"
Check ((Run $setup $quiet) -eq 0) "updates without being told the folder"
Check (Test-Path "$custom\Valhalla.exe") "finds the folder used last time"
Check (-not (Test-Path $default)) "makes no second copy"
Check ((Run "$custom\unins000.exe" $quiet) -eq 0) "uninstalls from another folder"

Check ((Get-Content $vault) -eq "stand-in for a vault") "never touches the vault"
