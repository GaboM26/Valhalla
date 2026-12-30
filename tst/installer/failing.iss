; The real installer plus a file that doesn't exist, so it fails after copying everything else.
; new.txt comes first, which gives the test time to lock it during the copy.
[Setup]
SourceDir=..\..\installer

[Files]
Source: "valhalla.iss"; DestDir: "{app}\_internal"; DestName: "new.txt"; Flags: ignoreversion

#include "..\..\installer\valhalla.iss"

[Files]
Source: "{src}\does-not-exist"; DestDir: "{app}"; Flags: external
