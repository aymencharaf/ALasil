# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path
from PyInstaller.utils.hooks import collect_submodules

project_root = Path(SPECPATH).resolve()
script_path = project_root / "ALASIL ACTIV" / "license_gen.py"

# بدون cryptography: التفعيل الآن بكود ثابت — لا توقيع ولا مفاتيح.
hidden = []
hidden += collect_submodules("PySide6.QtCore")
hidden += collect_submodules("PySide6.QtGui")
hidden += collect_submodules("PySide6.QtWidgets")

a = Analysis(
    [str(script_path)],
    pathex=[str(project_root), str(script_path.parent)],
    binaries=[],
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="ALASIL_License_Gen",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
