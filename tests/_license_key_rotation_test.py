#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""تدوير مفاتيح الترخيص AL2 — تحقق من إصلاح فقدان مفتاح البائع (§4).

1) ثبات المفتاح العام القديم ALASIL-PRIMARY (حرفياً — لا حذف/استبدال)
2) رمز قديم حقيقي يتحقق إن توفر fixture (وإلا skip معلن)
3) إصدار رمز بالمفتاح الجديد ALASIL-PRIMARY-2026
4) تحقق + تفعيل الرمز الجديد
5) رفض توقيع المفتاح الجديد عند الادعاء بأنه ALASIL-PRIMARY
6) رفض kid مجهول
7) تعدد المفاتيح بالتوازي (قديم + جديد + مفتاح اختبار معزول)
8) منع الإصدار بمفتاح غير مسجَّل في PUBLIC_KEYS
9) لا مفتاح خاص في ملفات العميل (مصادر + spec + gitignore)

isolated: APPDATA=tempfile قبل استيراد license · مفاتيح الاختبار كلها
مؤقتة معزولة — لا ensure_vendor_key على مسار البائع أبداً.
"""
import base64
import json
import os
import re
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "ALASIL ACTIV"))

# عزل التخزين قبل استيراد license (APP_DIR يُقرأ عند الاستيراد)
_TMP = Path(tempfile.mkdtemp(prefix="alasil_rot_"))
os.environ["APPDATA"] = str(_TMP)

import license as lic          # noqa: E402
import license_gen as lgen     # noqa: E402

errors = []
DEVICE = lic.machine_id()
OLD_KID = "ALASIL-PRIMARY"
NEW_KID = "ALASIL-PRIMARY-2026"
OLD_PUB = "2pNaBeaC6YhBXOgtWerIV1gKE4LyAMW7P0DgcOYmYdk"
NEW_PUB = "gWsiZGd1whkJIen8fepIP7-6qlRzksvmYq38-3-BhNk"


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def b64e(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def b64d(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def sign_payload(payload, key):
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    sig = key.sign(raw)
    return "AL2." + b64e(raw) + "." + b64e(sig)


def main():
    # ============================================================
    # 1) ثبات المفتاح العام القديم
    # ============================================================
    src = (ROOT / "license.py").read_text(encoding="utf-8")
    check('"ALASIL-PRIMARY": "%s",' % OLD_PUB in src,
          "1) المصدر يحمل الم العام القديم حرفياً (سطر واحد ثابت)")
    check(lic.PUBLIC_KEYS.get(OLD_KID) == OLD_PUB,
          "1) PUBLIC_KEYS[ALASIL-PRIMARY] = القيمة القديمة كما هي")
    check(NEW_KID in lic.PUBLIC_KEYS
          and lic.PUBLIC_KEYS[NEW_KID] == NEW_PUB,
          "1) الم العام الجديد مسجَّل تحت ALASIL-PRIMARY-2026")
    check(len(lic.PUBLIC_KEYS) >= 2,
          "1) كلا المفتاحين مسجَّلان بالتوازي (لم يُحذف القديم)")

    # مفتاح البائع (قراءة فقط — لا إنشاء): شرط أساسي للإصدارات الجديدة
    vkey, vpath = lgen._load_vendor_key()
    check(vkey is not None, f"مفتاح البائع موجود ({vpath})")
    if vkey is None:
        print("STOP: أنشئ المفتاح أولاً (المهمة1)")
        print(f"=== {len(errors)} FAILURES ===")
        for e in errors:
            print(" -", e)
        return 1
    check(lgen.public_key_b64(vkey) == NEW_PUB,
          "مفتاح البائع هو زوج الم العام الجديد (ALASIL-PRIMARY-2026)")
    check(str(vpath).startswith(str(Path.home()))
          and str(ROOT) not in str(vpath),
          "مسار المفتاح الخاص خارج المستودع")

    # ============================================================
    # 2) رمز قديم حقيقي — إن توفر fixture
    # ============================================================
    legacy = os.getenv("ALASIL_LEGACY_TOKEN", "").strip()
    fx = ROOT / "tests" / "fixtures" / "legacy_al2_token.txt"
    if not legacy and fx.exists():
        legacy = fx.read_text(encoding="utf-8").strip()
    if legacy:
        parts = legacy.split(".")
        kid_ok = False
        try:
            kid_ok = json.loads(b64d(parts[1])).get("kid") == OLD_KID
        except Exception:
            kid_ok = False
        p, status, msg = lic.verify_token(legacy)
        # التوقيع يسبق ربط الجهاز: device_mismatch/expired = التوقيع سليم
        check(kid_ok and status in ("valid", "expired", "device_mismatch"),
              f"2) رمز قديم حقيقي مقبول التوقيع ({status}: {msg})")
    else:
        print("skip2: لا يوجد رمز قديم حقيقي متاح (fixture) — "
              "يُفحص تلقائياً عند إضافة "
              "tests/fixtures/legacy_al2_token.txt")

    # ============================================================
    # 3) إصدار رمز بالمفتاح الجديد
    # ============================================================
    tok_new, err = lgen.issue_token(DEVICE, "annual", licensee="عميل2026",
                                    key=vkey)
    check(err is None and tok_new is not None
          and re.fullmatch(r"AL2\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+",
                           tok_new or "") is not None,
          f"3) إصدار بمفتاح البائع الجديد ({err})")
    kid_used = None
    if tok_new:
        try:
            kid_used = json.loads(b64d(tok_new.split(".")[1])).get("kid")
        except Exception:
            kid_used = None
    check(kid_used == NEW_KID,
          f"3) kid الرمز الجديد = ALASIL-PRIMARY-2026 ({kid_used})")

    # ============================================================
    # 4) تحقق + تفعيل الرمز الجديد
    # ============================================================
    if tok_new:
        p, status, msg = lic.verify_token(tok_new, device=DEVICE)
        check(status == "valid", f"4) الرمز الجديد يتحقق ({msg})")
        lic.LICENSE_FILE.parent.mkdir(parents=True, exist_ok=True)
        lic.LICENSE_FILE.write_text(
            json.dumps({"first_run": date.today().isoformat(),
                        "activated": False}), encoding="utf-8")
        ok, msg = lic.activate(tok_new)
        check(ok and lic.is_activated(),
              f"4) activate() يقبل الرمز الجديد ({msg})")
    else:
        check(False, "4) لا رمز جديد للتحقق منه (فشل الإصدار أعلاه)")

    # ============================================================
    # 5) المفتاح الجديد يدّعي ALASIL-PRIMARY → يُرفض
    # ============================================================
    forged = {
        "fmt": "AL2",
        "kid": OLD_KID,               # ادعاء الزاوية القديمة
        "plan": "annual",
        "device": DEVICE,
        "issued": date.today().isoformat(),
        "expires": (date.today() + timedelta(days=365)).isoformat(),
        "licensee": "",
    }
    tok5 = sign_payload(forged, vkey)  # موقَّع بالمفتاح الجديد
    p, status, msg = lic.verify_token(tok5, device=DEVICE)
    check(status == "bad_signature",
          f"5) توقيع الجديد بادعاء PRIMARY → مرفوض ({msg})")
    ok, msg = lic.activate(tok5)
    check(not ok, f"5) activate() يرفض المزورة ({msg})")

    # ============================================================
    # 6) kid مجهول → يُرفض
    # ============================================================
    unknown = dict(forged, kid="ALASIL-NOPE-999")
    tok6 = sign_payload(unknown, vkey)
    p, status, msg = lic.verify_token(tok6, device=DEVICE)
    check(status == "bad_signature" and "غير معروف" in msg,
          f"6) kid مجهول → مرفوض ({msg})")

    # ============================================================
    # 7) تعدد المفاتيح بالتوازي (مفتاح اختبار معزول ثالث)
    # ============================================================
    tdir = Path(tempfile.mkdtemp(prefix="alasil_rotkey_"))
    tkey, _ = lgen.ensure_vendor_key(
        key_path=str(tdir / "ed25519_private.pem"))   # معزول — لا مسار البائع
    lic.PUBLIC_KEYS["ALASIL-TEST-PAR"] = lgen.public_key_b64(tkey)
    tok7, err7 = lgen.issue_token(DEVICE, "multi_year", years=1, key=tkey)
    p7, st7, msg7 = (lic.verify_token(tok7, device=DEVICE)
                     if tok7 else (None, "invalid", err7))
    check(err7 is None and st7 == "valid",
          f"7) مفتاح اختبار ثالث يعمل بالتوازي ({msg7})")
    check(lic.PUBLIC_KEYS.get(OLD_KID) == OLD_PUB
          and lic.PUBLIC_KEYS.get(NEW_KID) == NEW_PUB,
          "7) بعد كل الاختبارات: كلا المفتاحين المسجَّلين كما هما")
    if tok_new:
        p, st, _ = lic.verify_token(tok_new, device=DEVICE)
        check(st == "valid", "7) رمز المفتاح الجديد ما يزال صالحاً")
    kids = {json.loads(b64d(t.split(".")[1]))["kid"]
            for t in (tok_new, tok7) if t}
    check(kids == {NEW_KID, "ALASIL-TEST-PAR"},
          f"7) كل kid يُحلّ بمفتاحه المستقل ({sorted(kids)})")

    # ============================================================
    # 8) منع الإصدار بمفتاح غير مسجَّل
    # ============================================================
    udir = Path(tempfile.mkdtemp(prefix="alasil_unreg_"))
    ukey, _ = lgen.ensure_vendor_key(
        key_path=str(udir / "unregistered.pem"))       # معزول وغير مسجَّل
    tok8, err8 = lgen.issue_token(DEVICE, "annual", key=ukey)
    check(tok8 is None and err8 is not None
          and "غير مسجَّل" in err8,
          f"8) مفتاح غير مسجَّل → الإصدار ممنوع ({err8})")
    check(lgen.kid_for_key(ukey) is None,
          "8) kid_for_key(ukey) = None (غير مطابق لقيد مسجل)")

    # ============================================================
    # 9) لا مفتاح خاص في ملفات العميل
    # ============================================================
    client_files = [
        "license.py", "main.py", "erp_pages.py", "scanner_server.py",
        "database.py", "receipt.py", "wholesale_page.py",
        "requirements.txt", "ALASIL POS.spec",
    ]
    leaks = []
    for rel in client_files:
        f = ROOT / rel
        if not f.exists():
            continue
        txt = f.read_text(encoding="utf-8", errors="ignore")
        if "BEGIN PRIVATE" in txt or "BEGIN ENCRYPTED PRIVATE" in txt:
            leaks.append(rel)
    check(not leaks, f"9) بلا مفتاح خاص في ملفات العميل ({leaks})")
    gsrc = (ROOT / "ALASIL ACTIV" / "license_gen.py").read_text(
        encoding="utf-8")
    check("BEGIN PRIVATE" not in gsrc,
          "9) أداة البائع لا تتضمن مادة المفتاح الخاص (فقط المسار)")
    spec = (ROOT / "ALASIL POS.spec").read_text(encoding="utf-8")
    check("ALASIL ACTIV" not in spec and "license_gen" not in spec
          and ".pem" not in spec,
          "9) حزمة العميل لا تضم أداة البائع أو ملفات pem")
    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    check("license_gen" not in main_src,
          "9) main.py لا يستورد أداة البائع")
    ig = (ROOT / ".gitignore").read_text(encoding="utf-8")
    check("*.pem" in ig, "9) .gitignore يستثني *.pem")
    pems = [p for p in ROOT.rglob("*.pem")
            if ".venv" not in str(p) and "_stubs" not in str(p)]
    check(not pems, f"9) لا ملفات pem داخل المستودع ({pems})")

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
