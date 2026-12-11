from pathlib import Path


src = Path(SPECPATH).resolve().parent / 'src'
analysis = Analysis(
    [str(src / 'elsa_segger_rtt' / '__main__.py')],
    pathex=[str(src)],
    datas=[(str(src / 'elsa_segger_rtt' / 'defaults.json'), 'elsa_segger_rtt')],
    excludes=['scipy', 'PyQt5', 'PyQt6', 'PySide2', 'PySimpleGUI', 'tkinter'],
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name='ELSA_SEGGER_RTT',
    upx=False,
    console=False,
)
collect = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    upx=False,
    name='ELSA_SEGGER_RTT',
)
