analysis = Analysis(
    ["src/valhalla/app/main.py"],
    pathex=["."],
    datas=[
        ("src/valhalla/app/valhalla.ico", "src/valhalla/app"),
        ("src/valhalla/languages/*.json", "src/valhalla/languages"),
    ],
)
executable = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="Valhalla",
    icon="src/valhalla/app/valhalla.ico",
    console=False,
)
COLLECT(executable, analysis.binaries, analysis.datas, name="Valhalla")
