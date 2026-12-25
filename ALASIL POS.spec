# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.utils.hooks import collect_all

# bcrypt + cryptography (التحقق من توقيع Ed25519 في license.py وقت التشغيل)
bcrypt_datas, bcrypt_binaries, bcrypt_hiddenimports = collect_all("bcrypt")
crypto_datas, crypto_binaries, crypto_hiddenimports = collect_all("cryptography")

# Runtime data files read via ROOT (main.py / database.py / spec_office.py)
project_datas = [
    ("styles.qss", "."),
    ("styles_dark.qss", "."),  # الوضع الليلي — بدونه يفشل تبديل الثيم في الحزمة
    ("assets", "assets"),
    ("business_types.json", "."),
]
# «top data» اختياري: المجلد أولاً (المصدر الرئيسي) ثم الملف المفرد القديم —
# يُضمَّن فقط عند وجوده، فالبناء من نسخة نظيفة بلاهما يعمل (التشغيل يعوّض).
import os as _os
for _td in ("top data", "top data.json"):
    if _os.path.exists(_td):
        project_datas.append((_td, "."))
        break

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=bcrypt_binaries + crypto_binaries,
    datas=bcrypt_datas + crypto_datas + project_datas,
    hiddenimports=bcrypt_hiddenimports + crypto_hiddenimports,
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
    [],
    exclude_binaries=True,
    name="ALASIL POS",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="ALASIL POS",
)
