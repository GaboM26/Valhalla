; The real installer plus a file that doesn't exist, so it fails after copying everything else.
#include "..\..\installer\valhalla.iss"

[Setup]
SourceDir=..\..\installer

[Files]
Source: "{src}\does-not-exist"; DestDir: "{app}"; Flags: external
