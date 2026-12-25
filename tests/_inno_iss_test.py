#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Inno Setup (المرحلةI) — اختبار ضمانات التغليف.

S1) AppId ثابت (الترقية فوق) · S2) البيانات في APPDATA ولا تُلمس
S3) لا SQL/تشغيل ترحيلات من المُثبِّت · S4) الإزالة: حذف البيانات
    بتصريح فقط (DEFAULT2 = إبقاء) · S5) اختصارات + تشغيل + مجلد المجموعة
S6) ترقية: PrepareToInstall لا يحذف شيئاً · S7) PyInstaller spec موجود
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
iss = ROOT / "ALASIL_POS.iss"
errors = []


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def main():
    check(iss.exists(), "S0: ALASIL_POS.iss موجود")
    text = iss.read_text(encoding="utf-8")

    check('{{8F3C2A19-6D4E-4B7A-9C11-A1A511000001' in text,
          "S1: AppId ثابت للترقية فوق")
    check("UninstallDisplayName" in text, "S1: اسم الإزالة معرَّف")
    check("{userappdata}\\ALASIL" in text, "S2: مسار البيانات APPDATA")
    check("لا نلمس أي ملف بيانات" in text,
          "S2: تعهد عدم لمس بيانات العميل عند التثبيت")
    code_part = text.split("[Code]")[0]
    check(".sql" not in code_part.lower(), "S3: لا ملفات SQL في التثبيت")
    non_comment = [ln for ln in code_part.splitlines()
                   if "run_migrations" in ln and not ln.strip().startswith(";")]
    check(not non_comment, "S3: لا تشغيل migration خارج تعليقات التوثيق")
    check("MB_DEFBUTTON2" in text,
          "S4: حذف البيانات بتصريح — الزر الافتراضي إبقاء")
    check("DelTree(DataDir()" in text and "IDYES" in text,
          "S4: الحذف مشروط بـYES صريح فقط")
    check('Tasks: desktopicon' in text and "{group}\\{#MyAppName}" in text,
          "S5: اختصارات سطح المكتب ومجموعة القائمة")
    check('Filename: "{app}\\{#MyAppExeName}"' in text and "postinstall" in text,
          "S5: تشغيل بعد التثبيت")
    check("existing customer data preserved" in text,
          "S6: الترقية تُسجّل حفظ البيانات ولا تحذف")
    check("لا فحص ولا حذف لقاعدة بيانات" in text, "S6: تعهد صريح في الترقية")
    check((ROOT / "ALASIL POS.spec").exists(),
          "S7: spec PyInstaller موجود للبناء المسبق")
    check("#if FileExists" in text, "S8: الأيقونة شرطية (بناء لا ينكسر بغيبتها)")

    print()
    if errors:
        print(f"=== {len(errors)} FAILURES ===")
        for e in errors:
            print(" -", e)
        return 1
    print("ALL OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
