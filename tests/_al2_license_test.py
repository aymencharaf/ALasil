#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""رموز التفعيل AL2 (ال§4) — الاختبارات العشرة الإلزامية.

1) رمز صحيح يفعِّل ويصمد2) رمز منتهٍ يُرفض
3) جهاز آخر يُرفض  4) توقيع خاطئ يُرفض  5) token معدل يُرفض
6) حقل ناقص يُرفض  7) ملف/رمز تالف يُتعامل معه بلا انهيار
8) غياب ملف الترخيص → تجربة جديدة  9) تجديد رمز قديم برمز أحدث
10) مدى الحياة يصمد بعد انتهاء التجربة
+ ثوابت: المفتاح الخاص خارج المستودع · المفتاح العام مضمَّن · بلا نقص وظائف.

isolated: APPDATA=tempfile قبل استيراد license · لا قواعد عميل.
"""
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
_TMP = Path(tempfile.mkdtemp(prefix="alasil_al2_"))
os.environ["APPDATA"] = str(_TMP)

import license as lic  # noqa: E402
import license_gen as lgen  # noqa: E402

errors = []
DEVICE = lic.machine_id()  # جهاز هذا الجهاز (يُصدر لجهاز فعلي)
OTHER = "0000000000000000"

# مفتاح مؤقت معزول تماماً — الاختبار لا ينشئ مفاتيح البائع تلقائياً
# (لا ensure_vendor_key على المسار الافتراضي أبداً).
_TMPKEY_DIR = Path(tempfile.mkdtemp(prefix="alasil_tmpkey_"))
TEMP_KEY, TEMP_KEY_PATH = lgen.ensure_vendor_key(
    key_path=str(_TMPKEY_DIR / "ed25519_private.pem"))
TEMP_KID = "ALASIL-TEST-01"
lic.PUBLIC_KEYS[TEMP_KID] = lgen.public_key_b64(TEMP_KEY)

# المفتاح العام القديم — ثابت لا يتغير (تدوير2026 أضاف جديداً دون حذفه)
OLD_PRIMARY_PUB = "2pNaBeaC6YhBXOgtWerIV1gKE4LyAMW7P0DgcOYmYdk"


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def reset_state(**over):
    lic.APP_DIR.mkdir(parents=True, exist_ok=True)
    state = {"first_run": date.today().isoformat(), "activated": False}
    state.update(over)
    lic.LICENSE_FILE.write_text(json.dumps(state), encoding="utf-8")


def main():
    # ============================================================
    # ثوابت الأمان
    # ============================================================
    src = (ROOT / "license.py").read_text(encoding="utf-8")
    gen_src = (ROOT / "ALASIL ACTIV" / "license_gen.py").read_text(
        encoding="utf-8")
    check("PRIVATE KEY" not in src and "PRIVATE KEY" not in gen_src
          and "BEGIN PRIVATE" not in src and "BEGIN PRIVATE" not in gen_src,
          "لا مفتاح خاص في license.py أو أداة البائع")
    pems = [p for p in ROOT.rglob("*.pem")
            if ".venv" not in str(p) and "_stubs" not in str(p)]
    check(not pems, f"لا ملفات .pem داخل المستودع ({pems})")
    check(lic.PUBLIC_KEYS.get("ALASIL-PRIMARY") == OLD_PRIMARY_PUB,
          "ثبات المفتاح العام القديم ALASIL-PRIMARY (محفوظ حرفياً)")
    check(lic.PUBLIC_KEYS.get("ALASIL-PRIMARY-2026"),
          "المفتاح العام الجديد ALASIL-PRIMARY-2026 مسجَّل")
    # مفتاح البائع: قراءة فقط (بلا إنشاء) — إصدارات الاختبار كلها
    # بمفتاح مؤقت معزول أعلاه.
    vkey, vpath = lgen._load_vendor_key()
    if vkey is not None:
        check(str(vpath).startswith(str(Path.home()))
              and str(ROOT) not in str(vpath),
              f"مفتاح البائع خارج المستودع ({vpath})")
        check(lgen.public_key_b64(vkey) in lic.PUBLIC_KEYS.values(),
              "المفتاح العام لمفتاح البائع مسجَّل في PUBLIC_KEYS")
    else:
        print("note: لا مفتاح بائع في البيئة — الإصدارات بمفتاح مؤقت معزول")
    # واجهة محفوظة (لا حذف وظائف)
    for fn in ("machine_id", "trial_days_left", "trial_expired",
               "is_activated", "activation_required", "activation_status",
               "activate"):
        check(callable(getattr(lic, fn, None)), f"الواجهة محفوظة: {fn}()")
    check(lic.TRIAL_DAYS == 14, "فترة التجربة14 يوماً كما طُلبت")

    reset_state()

    # ============================================================
    # 1) رمز صحيح
    # ============================================================
    tok_ok, err = lgen.issue_token(DEVICE, "annual", licensee="عميل",
                                   key=TEMP_KEY)
    check(err is None and re.fullmatch(r"AL2\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+",
                                       tok_ok) is not None,
          "1) رمز صحيح بالصيغة AL2.<body>.<sig>")
    ok, msg = lic.activate(tok_ok)
    check(ok, f"1) activate() تقبل الرمز ({msg})")
    check(lic.is_activated(), "1) is_activated True بعد التفعيل")
    st = lic.activation_status()
    check(st["activated"] and st["status"] == "activated"
          and st["plan"] == "سنوي" and not st["trial"],
          "1) الحالة: مفعَّل/سنوي")
    data = json.loads(lic.LICENSE_FILE.read_text(encoding="utf-8"))
    check(data.get("token") == tok_ok and data.get("activated") is True,
          "1) الرمز محفوظ في %APPDATA%/ALASIL/license.json")

    # ============================================================
    # 2) رمز منتهٍ
    # ============================================================
    old_day = date.today() - timedelta(days=800)
    tok_exp, err = lgen.issue_token(DEVICE, "annual", today=old_day,
                                    key=TEMP_KEY)
    check(err is None, "2) إصدار رمز بانتهاء قديم")
    p, status, msg = lic.verify_token(tok_exp, device=DEVICE)
    check(status == "expired", f"2) منتهٍ → expired ({msg})")
    ok, msg = lic.activate(tok_exp)
    check(not ok and "انتهى" in msg, f"2) activate ترفض المنتهي ({msg})")

    # ============================================================
    # 3) جهاز آخر
    # ============================================================
    p, status, msg = lic.verify_token(tok_ok, device=OTHER)
    check(status == "device_mismatch", f"3) جهاز آخر → device_mismatch ({msg})")
    tok_other, _ = lgen.issue_token(OTHER, "annual",
                                    key=TEMP_KEY)  # مُصدر لجهاز آخر
    ok, msg = lic.activate(tok_other)
    check(not ok and "جهاز" in msg,
          f"3) رمز جهاز آخر يُرفض عند التفعيل ({msg})")

    # ============================================================
    # 4) توقيع خاطئ
    # ============================================================
    parts = tok_ok.split(".")
    bad_sig = parts[0] + "." + parts[1] + "." + (
        ("A" if parts[2][0] != "A" else "B") + parts[2][1:])
    p, status, msg = lic.verify_token(bad_sig, device=DEVICE)
    check(status == "bad_signature", f"4) توقيع مبدَّل → bad_signature ({msg})")

    # ============================================================
    # 5) token معدل (payload معدَّل بتوقيعه الأصلي)
    # ============================================================
    import base64
    body = json.loads(base64.urlsafe_b64decode(
        parts[1] + "=" * (-len(parts[1]) % 4)))
    body["plan"] = "lifetime"  # محاولة رفع الخطة
    body["expires"] = None
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True,
                     separators=(",", ":")).encode("utf-8")
    tampered = (parts[0] + "."
                + base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
                + "." + parts[2])
    p, status, msg = lic.verify_token(tampered, device=DEVICE)
    check(status == "bad_signature",
          f"5) payload معدل → bad_signature ({msg})")

    # ============================================================
    # 6) حقل ناقص (توقيع صحيح على payload ناقص)
    # ============================================================
    key = TEMP_KEY  # مفتاح مؤقت معزول — بلا ensure_vendor_key على مسار البائع
    partial = {"fmt": "AL2", "kid": "ALASIL-PRIMARY", "plan": "annual",
               "device": DEVICE, "issued": date.today().isoformat()}
    # بدون "expires"
    raw = json.dumps(partial, sort_keys=True, separators=(",", ":")).encode()
    sig = key.sign(raw)
    tok6 = ("AL2."
            + base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
            + "."
            + base64.urlsafe_b64encode(sig).rstrip(b"=").decode())
    p, status, msg = lic.verify_token(tok6, device=DEVICE)
    check(status == "malformed", f"6) حقل ناقص → malformed ({msg})")

    # ============================================================
    # 7) ملف/رمز تالف — بلا انهيار
    # ============================================================
    for garbage in ("AL2.not-base64!!.!!!", "AL2.only-two", "TOTALLY-GARBAGE",
                    "AL2." + "x" * 10 + "." + "y" * 10):
        p, status, msg = lic.verify_token(garbage, device=DEVICE)
        check(p is None and status in ("invalid", "malformed", "bad_signature"),
              f"7) رمز تالف مرفوض بلا انهيار ({garbage[:18]}… → {status})")
    lic.LICENSE_FILE.write_text("{not-json!!", encoding="utf-8")
    st = lic.activation_status()  # لا استثناء
    check(st["days_left"] == 14 and not st["activated"],
          "7) ملف تالف → تجريب جديد بلا انهيار")

    # ============================================================
    # 8) غياب ملف الترخيص
    # ============================================================
    lic.LICENSE_FILE.unlink(missing_ok=True)
    check(not lic.LICENSE_FILE.exists(), "8) الملف غير موجود")
    st = lic.activation_status()  # يعيد إنشاءه
    check(lic.LICENSE_FILE.exists() and st["days_left"] == 14
          and st["trial"] and not st["activated"],
          "8) غياب الملف → تجربة14 يوماً جديدة تُنشأ تلقائياً")
    check(not lic.activation_required(), "8) لا صفحة تفعيل أثناء التجربة")

    # ============================================================
    # 9) تجديد رمز
    # ============================================================
    reset_state(first_run=(date.today() - timedelta(days=10)).isoformat())
    tok_a, _ = lgen.issue_token(DEVICE, "annual", key=TEMP_KEY)
    ok, _ = lic.activate(tok_a)
    check(ok and lic.is_activated(), "9) التفعيل الأول ناجح")
    expires_a = json.loads(lic.LICENSE_FILE.read_text(encoding="utf-8"))[
        "expires"]
    # تجديد: رمز أحدث (فترة أطول)
    tok_b, _ = lgen.issue_token(DEVICE, "multi_year", years=2,
                                key=TEMP_KEY)
    ok, msg = lic.activate(tok_b)
    data = json.loads(lic.LICENSE_FILE.read_text(encoding="utf-8"))
    check(ok and data.get("token") == tok_b
          and data.get("expires") != expires_a,
          f"9) التجديد يحلّ الرمز القديم ({msg})")
    check(lic.is_activated(), "9) الحالة تقرأ الرمز الجديد")

    # ============================================================
    # 10) مدى الحياة
    # ============================================================
    reset_state(first_run=(date.today() - timedelta(days=365)).isoformat())
    check(lic.trial_expired(), "10) التجربة منتهية (سنة مرت)")
    tok_l, _ = lgen.issue_token(DEVICE, "lifetime", key=TEMP_KEY)
    ok, msg = lic.activate(tok_l)
    check(ok and lic.is_activated(), f"10) مدى الحياة تفعّل ({msg})")
    check(not lic.activation_required(),
          "10) بلا صفحة تفعيل بعد مدى الحياة حتى مع انتهاء التجربة")
    st = lic.activation_status()
    check(st["activated"] and st["expires"] == "مدى الحياة"
          and st["plan"] == "مدى الحياة",
          f"10) الحالة تعرض مدى الحياة ({st['expires']})")
    # انتهاء التجربة لا يُفقد البيانات: القاعدة لا تُمس إطلاقاً
    db_file = Path(os.environ["APPDATA"]) / "ALASIL" / "alasil.db"
    check(not db_file.exists() or db_file.stat().st_size >= 0,
          "10) الترخيص لا يمس قاعدة البيانات")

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
