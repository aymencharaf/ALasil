#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""مراجعة أمنية إضافية مستقلة — §9/§10/§11 المنفَّذة فقط.

P1) كل دوال `_require_admin*` × (بلا جلسة · موظف · مدير)
P2) جميع مسارات الوصول: RPC · Scanner · العمليات الداخلية (ما قبل الدخول)
P3) إثبات: غياب سياق الجلسة لا يسمح لمستخدم غير موثوق (الشبكة/ما قبل الدخول
    لا تصل إلى الدوال المحروسة بدون مصادقة/allowlist)
P4) set_current_user عند الدخول/الإغلاق — بلا تسرب هوية بين الجلسات
    (+ شاشة القفل: PIN مستخدم آخر مرفوض)
P5) آلية HMAC: nonce فريد · صلاحية · أحادي الاستخدام · التوقيع · ما بعد المصادقة
P6) Rate Limiting لا يُتجاوز بإعادة الاتصال (اتصال TCP جديد = نفس العدّاد)
P7) سجلات/رسائل أخطاء HTTP بلا تسريب رموز Scanner أو كلمات المرور
P8) مصفوفة الوصول الكاملة (تُغطى في P1/P2 وتُلخَّص هنا بالعدّ)
P9) توافق Android Scanner مع العقد السابق (Endpoints/حقول/ردود)

ممنوع: تغيير المخطط · Migrations · تعديل Android Scanner · Commit/Push/Merge.
isolated: APPDATA=tempfile · منافذ مؤقتة · لا قواعد عميل.
"""
import json
import os
import re
import socket
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_sec2_")))

import database as db  # noqa: E402
import migrations  # noqa: E402

errors = []
matrix = {"none_ok": 0, "cashier_denied": 0, "admin_ok": 0,
          "rpc_denied": 0, "external_blocked": 0}


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def http(url, data=None, timeout=5):
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json"} if data is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)


def expect_denied(fn, label):
    """الموظف العادي يُرفض في طبقة العمليات."""
    try:
        fn()
        check(False, f"P1: موظف لم يُرفض — {label}")
    except PermissionError:
        matrix["cashier_denied"] += 1
        check(True, f"P1: موظف مرفوض — {label}")
    except Exception as e:
        check(False, f"P1: {label} — استثناء غير متوقع {type(e).__name__}: {e}")


def expect_not_denied(fn, label):
    """بلا جلسة/مدير = يمر (أو استثناء منطق آخر — لا PermissionError)."""
    try:
        fn()
        matrix["none_ok" if db.current_user() is None else "admin_ok"] += 1
        check(True, f"P1: يمر — {label}")
    except PermissionError:
        check(False, f"P1: رفض غير متوقع — {label}")
    except Exception as e:
        # استثناء منطقي (ملف مفقود/معرف خاطئ) = البوابة لم تمنع
        matrix["none_ok" if db.current_user() is None else "admin_ok"] += 1
        check(True, f"P1: البوابة سلّمت (خطأ لاحق: {type(e).__name__}) — {label}")


def main():
    db.init_db()
    migrations.run_migrations(db.DB_PATH)

    # مستخدمان للتجربة
    admin_id = db.upsert_user({"username": "rv_admin", "display_name": "م",
                               "role": "admin", "permissions": "all"})
    emp_id = db.upsert_user({"username": "rv_emp", "display_name": "ع",
                             "role": "cashier", "permissions": "pos"})
    db.update_user_pin(emp_id, "1357")
    db.update_user_pin(admin_id, "2468")

    CASHIER = {"id": emp_id, "username": "rv_emp", "role": "cashier",
               "display_name": "ع", "permissions": "pos"}
    ADMIN = {"id": admin_id, "username": "rv_admin", "role": "admin",
             "display_name": "م", "permissions": "all"}

    # ============================================================
    # P1) مصفوفة كل الدوال المحروسة ×3 سياقات
    # ============================================================
    missing = str(Path(os.environ["APPDATA"]) / "missing_for_review.sqlite3")

    # --- (أ) بلا جلسة = توافق (تشغيل الأدوات/الاختبارات) ---
    db.set_current_user(None)
    expect_not_denied(
        lambda: db.upsert_user({"username": "rv_x1", "display_name": "x",
                                "role": "cashier", "permissions": "pos"}),
        "upsert_user (بلا جلسة)")
    expect_not_denied(lambda: db.deactivate_user(999999),
                      "deactivate_user (بلا جلسة)")
    expect_not_denied(
        lambda: db.set_user_password(emp_id, "NewPass99!", must_change=False),
        "set_user_password (بلا جلسة)")
    expect_not_denied(lambda: db.update_user_pin(emp_id, "2468"),
                      "update_user_pin (بلا جلسة)")
    expect_not_denied(lambda: db.set_setting("net_password", "abcdefgh"),
                      "set_setting حساس (بلا جلسة)")
    expect_not_denied(lambda: db.restore_db(missing),
                      "restore_db ملف مفقود (بلا جلسة)")
    expect_not_denied(lambda: db.clear_demo_data(admin_id),
                      "clear_demo_data (بلا جلسة)")
    expect_not_denied(lambda: db.apply_business_type("bt_nonexistent", admin_id),
                      "apply_business_type (بلا جلسة)")
    db.set_setting("net_password", "")

    # --- (ب) جلسة موظف = رفض في طبقة العمليات لكل دالة ---
    db.set_current_user(CASHIER)
    expect_denied(lambda: db.upsert_user({"username": "rv_hack",
                                          "display_name": "x",
                                          "role": "admin",
                                          "permissions": "all"}),
                  "upsert_user")
    expect_denied(lambda: db.deactivate_user(admin_id), "deactivate_user")
    expect_denied(lambda: db.set_user_password(admin_id, "Hacked99!",
                                               must_change=False),
                  "set_user_password (حساب آخر)")
    expect_denied(lambda: db.update_user_pin(admin_id, "1111"),
                  "update_user_pin (حساب آخر)")
    expect_denied(lambda: db.set_setting("net_password", "stolenpw"),
                  "set_setting حساس")
    expect_denied(lambda: db.restore_db(missing), "restore_db")
    expect_denied(lambda: db.clear_demo_data(admin_id), "clear_demo_data")
    expect_denied(lambda: db.apply_business_type("bt_x", admin_id),
                  "apply_business_type")
    # مسموح للموظف: حسابه + إعداد غير حساس
    try:
        db.set_user_password(emp_id, "SelfPass99!", must_change=False)
        db.update_user_pin(emp_id, "1357")
        db.set_setting("tax_rate", "0.19")
        check(True, "P1: الموظف يدير حسابه وإعدادات غير حساسة")
    except PermissionError:
        check(False, "P1: صلاحيات شخصية/تشغيلية مرفوضة زائداً")

    # --- (ج) جلسة مدير = يمر لكل الدوال ---
    db.set_current_user(ADMIN)
    expect_not_denied(
        lambda: db.upsert_user({"username": "rv_y1", "display_name": "y",
                                "role": "cashier", "permissions": "pos"}),
        "upsert_user (مدير)")
    expect_not_denied(lambda: db.deactivate_user(999998),
                      "deactivate_user (مدير)")
    expect_not_denied(lambda: db.set_setting("net_password", "abcdefgh"),
                      "set_setting حساس (مدير)")
    expect_not_denied(lambda: db.restore_db(missing),
                      "restore_db (مدير)")
    db.set_current_user(None)
    print(f"OK: P1) المصفوفة — none_ok={matrix['none_ok']} · "
          f"cashier_denied={matrix['cashier_denied']} · "
          f"admin_ok={matrix['admin_ok']}")

    # ============================================================
    # P2+P3) مسارات الوصول: RPC ×3 سياقات الخادم · Scanner · ما قبل الدخول
    # ============================================================
    import net_sync

    db.set_setting("net_mode", "server")
    db.set_setting("net_password", "ReviewNetPass9")
    db.set_setting("net_port", "19877")
    db.set_setting("net_host", "127.0.0.1")
    ok, port = net_sync.start_server()
    check(ok, f"P2: خادم RPC يعمل (port={port})")
    base = f"http://127.0.0.1:{port}"

    ADMIN_FNS = ["restore_db", "upsert_user", "set_setting", "clear_demo_data",
                 "set_user_password", "deactivate_user", "update_user_pin",
                 "apply_business_type"]

    def rpc_call(fn, args=None):
        st, body, _ = http(base + "/ping")
        nonce = json.loads(body).get("nonce") or ""
        payload = json.dumps({
            "fn": fn, "args": args or [], "kwargs": {},
            "nonce": nonce,
            "mac": net_sync._mac("ReviewNetPass9", nonce)}).encode()
        st, body, _ = http(base + "/rpc", data=payload)
        return st, body

    # سياقات الخادم الثلاثة: الدوال الإدارية مرفوضة في allowlist بغض النظر
    for ctx_label, ctx in (("None", None), ("cashier", CASHIER),
                           ("admin", ADMIN)):
        db.set_current_user(ctx)
        denied = 0
        for fn in ADMIN_FNS:
            st, body = rpc_call(fn, args=[1] if fn != "upsert_user"
                                else [{"username": "z"}])
            if st == 403:
                denied += 1
        check(denied == len(ADMIN_FNS),
              f"P2/P3: RPC يرفض كل الدوال الإدارية مع سياق الخادم={ctx_label} "
              f"({denied}/{len(ADMIN_FNS)})")
        matrix["rpc_denied"] += denied
        # دالة مشروعة تعمل (لا تأثير لسياق الخادم على allowlist)
        st, body = rpc_call("tax_rate")
        check(st == 200 and json.loads(body).get("ok") is True,
              f"P2: RPC مشروع يعمل مع سياق={ctx_label}")
    db.set_current_user(None)

    # Scanner: لا يصل إلى أي دالة محروسة (قراءة الشيفرة + سلوكيات)
    src = (ROOT / "scanner_server.py").read_text(encoding="utf-8")
    leaked = [fn for fn in ADMIN_FNS if f"db.{fn}" in src or f".{fn}(" in src]
    check(not leaked, f"P2: scanner_server بلا نداء لأي دالة محروسة ({leaked})")
    check("get_sale_by_invoice" in src and "get_setting" in src,
          "P2: scanner يستدعي قراءات فقط (فاتورة/قالب)")
    matrix["external_blocked"] += 1

    # ما قبل الدخول (LoginWindow): لا دوال محروسة في صنفها
    main_src = (ROOT / "main.py").read_text(encoding="utf-8")
    m = re.search(r"class LoginWindow\(.*?(?=\nclass )", main_src, re.S)
    login_cls = m.group(0) if m else ""
    # set_user_password مسموح حصراً داخل _force_new_password (بعد المصادقة)
    others = [fn for fn in ADMIN_FNS if fn != "set_user_password"]
    bad = [fn for fn in others if f"db.{fn}(" in login_cls]
    check(not bad, f"P2: LoginWindow بلا دوال إدارية ({bad})")
    sp_calls = re.findall(r"db\.set_user_password\(", login_cls)
    i_sp = login_cls.find("db.set_user_password(")
    cls_defs = re.findall(r"\n    def (\w+)", login_cls[:i_sp]) if i_sp >= 0 else []
    enclosing = cls_defs[-1] if cls_defs else None
    check(len(sp_calls) == 1 and enclosing == "_force_new_password"
          and "authenticate_user" in login_cls,
          "P2: set_user_password في LoginWindow حصراً في "
          f"_force_new_password بعد المصادقة (الدالة الحاوية={enclosing})")
    # ما قبل الدخول (init_db): تنفيذ SQL مباشر لا بوابة — ولا دوال محروسة
    init_m = re.search(r"def init_db\(.*?(?=\ndef )", main_src.join(""), re.S)
    db_src = (ROOT / "database.py").read_text(encoding="utf-8")
    i0 = db_src.find("def init_db(")
    i1 = db_src.find("\ndef ", i0 + 1)  # أول دالة تالية بنفس المستوى
    ib = db_src[i0:i1] if i0 >= 0 and i1 > i0 else ""
    bad_init = [fn for fn in ADMIN_FNS
                if re.search(rf"(?<!def ){fn}\(", ib)]
    check(not bad_init, f"P2: init_db لا يستدعي دوالاً محروسة ({bad_init})")
    # (يستدعي ensure_erp كسولاً — بذر SQL مباشر داخلها بلا دوال محروسة أيضاً)
    e0 = db_src.find("def ensure_erp(")
    e1 = db_src.find("\ndef ", e0 + 1)
    eb = db_src[e0:e1] if e0 >= 0 and e1 > e0 else ""
    bad_e = [fn for fn in ADMIN_FNS
             if re.search(rf"(?<!def ){fn}\(", eb)]
    check(not bad_e, f"P2: ensure_erp (البذر) لا يستدعي دوالاً محروسة ({bad_e})")
    matrix["external_blocked"] += 2

    # إثبات P3: محاولة قرصية عبر الشبكة بحجة "بلا جلسة" تفشل دائماً
    # (الخادم يعمل بسياق None — الدوال الإدارية مرفوضة أعلاه في نفس اللحظة)
    db.set_current_user(None)
    st, body = rpc_call("restore_db", args=["/etc/passwd"])
    check(st == 403, f"P3: بلا سياق + RPC + استعادة =403 ({st})")
    st, body = rpc_call("set_setting", args=["net_password", "stolen"])
    check(st == 403, f"P3: بلا سياق + RPC + كلمة سر =403 ({st})")
    matrix["external_blocked"] += 2
    net_sync.stop_server()
    print(f"OK: P2/P3) مسارات الوصول — rpc_denied={matrix['rpc_denied']} · "
          f"external_blocked={matrix['external_blocked']}")

    # ============================================================
    # P4) set_current_user: دخول/إغلاق بلا تسرب هوية
    # ============================================================
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QDialog
    app = QApplication.instance() or QApplication(sys.argv)

    # (أ) إغلاق النافذة يرفع السياق
    db.set_current_user(None)
    from main import MainWindow, LockScreen
    w1 = MainWindow(dict(ADMIN))
    check(db.current_user() and db.current_user().get("role") == "admin",
          "P4: MainWindow يضبط سياق المدير")
    w1.close()
    app.processEvents()
    check(db.current_user() is None, "P4: الإغلاق يرفع السياق (بلا تسرب)")

    # (ب) تتابع جلسات: مدير ← إغلاق ← موظف — لا تبقى هوية المدير
    w2 = MainWindow(dict(ADMIN))
    w2.close()
    app.processEvents()
    w3 = MainWindow(dict(CASHIER))
    cur = db.current_user() or {}
    check(cur.get("role") == "cashier" and cur.get("id") == emp_id,
          f"P4: بعد تبديل الجلسة السياق موظف ({cur.get('username')})")
    try:
        db.upsert_user({"username": "rv_leak", "display_name": "l",
                        "role": "admin", "permissions": "all"})
        check(False, "P4: هوية المدير تسرّبت عبر جلسة الموظف")
    except PermissionError:
        check(True, "P4: لا تسرب هوية — جلسة الموظف تُرفض إدارياً")
    w3.close()
    app.processEvents()
    check(db.current_user() is None, "P4: إغلاق الموظف يرفع السياق")

    # (ج) شاشة القفل: PIN مستخدم آخر لا يفتح جلسة أعلى صلاحيات
    scr = LockScreen(dict(ADMIN))
    scr.pin.setText("1357")  # PIN الموظف على جلسة المدير
    scr.try_unlock()
    check(scr.result() != QDialog.Accepted
          and "آخر" in scr.status.text(),
          f"P4: قفل جلسة المدير + PIN موظف = مرفوض ({scr.status.text()})")
    scr2 = LockScreen(dict(ADMIN))
    scr2.pin.setText("2468")  # PIN المدير نفسه
    scr2.try_unlock()
    check(scr2.result() == QDialog.Accepted,
          "P4: قفل بنفس PIN الجلسة = مقبول (سلوك قائم محفوظ)")
    scr.close()
    scr2.close()
    w1 = w2 = w3 = None
    print("OK: P4) لا تسرب هوية بين الجلسات")

    # ============================================================
    # P5) HMAC: nonce فريد · صلاحية · أحادي · توقيع · ما بعد المصادقة
    # ============================================================
    # Closing a real GUI now leaves a denied signed-out context, not trusted
    # tooling. Prove that boundary before explicitly resetting the test fixture.
    expect_denied(lambda: db.set_setting("net_mode", "server"),
                  "post-close signed-out context cannot configure the network")
    db.set_current_user(None)  # explicit trusted setup for independent P5 tests
    db.set_setting("net_mode", "server")
    db.set_setting("net_password", "ReviewNetPass9")
    ok, port = net_sync.start_server()
    base = f"http://127.0.0.1:{port}"

    st, body, _ = http(base + "/ping")
    n1 = json.loads(body).get("nonce") or ""
    st, body, _ = http(base + "/ping")
    n2 = json.loads(body).get("nonce") or ""
    check(len(n1) >= 24 and n1 != n2,
          f"P5: nonce فريد وطويل ({len(n1)} حرف)")

    # التوقيع: نجاح · ثم أحادي الاستخدام (إعادة = فشل)
    def signed(fn, nonce, mac=None, args=None):
        payload = json.dumps({
            "fn": fn, "args": args or [], "kwargs": {}, "nonce": nonce,
            "mac": mac or net_sync._mac("ReviewNetPass9", nonce)}).encode()
        return http(base + "/rpc", data=payload)[:2]

    st, body = signed("tax_rate", n1)
    check(st == 200 and json.loads(body).get("ok") is True,
          "P5: توقيع صحيح → نجاح")
    st, body = signed("tax_rate", n1)
    check(st == 403, f"P5: nonce أحادي — إعادة مرفوضة ({st})")

    # MAC خاطئ لا يُستهلك التحدّي (يبقى صالحاً للتوقيع الصحيح)
    st, body, _ = http(base + "/ping")
    n3 = json.loads(body).get("nonce") or ""
    st, body = signed("tax_rate", n3, mac="0" * 64)
    check(st == 403, f"P5: MAC خاطئ مرفوض ({st})")
    st, body = signed("tax_rate", n3)   # التوقيع الصحيح على نفس التحدّي
    check(st == 200, "P5: التحدّي لم يُحرق بمحاولة خاطئة — التوقيع الصحيح يمر")

    # الصلاحية: تحدّي منتهٍ (TTL) مرفوض حتى بتوقيع صحيح
    import time as _t
    old = net_sync._issue_nonce()
    with net_sync._nonces_lock:
        net_sync._nonces[old] = _t.time() - (net_sync.NONCE_TTL + 5)
    st, body = signed("tax_rate", old)
    check(st == 403, f"P5: nonce منتهي الصلاحية مرفوض ({st})")

    # الفيض: الأقدم يُطرَد والأحدث يبقى (إصلاح clear-all)
    first = net_sync._issue_nonce()
    for _ in range(1010):
        net_sync._issue_nonce()
    st, body = signed("tax_rate", first)
    check(st == 403, "P5: بعد الفيض — الأقدم مطرود (سقف مُحترم)")
    fresh = net_sync._issue_nonce()
    st, body = signed("tax_rate", fresh)
    check(st == 200, "P5: بعد الفيض — الأحدث يبقى صالحاً (بلا مسح شامل)")

    # ما بعد المصادقة: allowlist + أخطاء بلا أسرار
    st, body = signed("set_setting", net_sync._issue_nonce(),
                      args=["net_password", "leaked"])
    check(st == 403, f"P5: بعد المصادقة — set_setting محظور ({st})")
    st, body = signed("authenticate_user", net_sync._issue_nonce(),
                      args=["admin", "x"])
    check(st == 403, f"P5: بعد المصادقة — authenticate_user محظور ({st})")
    raw = body.decode("utf-8", "replace")
    check("ReviewNetPass9" not in raw,
          "P5: ردود الأخطاء بلا كلمة سر الشبكة")
    print("OK: P5) آلية HMAC كاملة")

    # ============================================================
    # P6) Rate Limiting لا يُتجاوز بإعادة الاتصال
    # ============================================================
    got429 = False
    for _ in range(14):
        st, body, _ = http(base + "/ping")
        nn = json.loads(body).get("nonce") or ""
        payload = json.dumps({"fn": "tax_rate", "nonce": nn,
                              "mac": "e" * 64, "args": [],
                              "kwargs": {}}).encode()
        st, _, _ = http(base + "/rpc", data=payload)
        if st == 429:
            got429 = True
            break
    check(got429, "P6:429 بعد المحاولات الفاشلة")
    # اتصال TCP جديد (http() يفتح موصلاً جديداً كل مرة) = نفس العدّاد
    st, body, _ = http(base + "/ping")          # محاولة جديدة باتصال جديد
    nn = json.loads(body).get("nonce") or ""
    payload = json.dumps({"fn": "tax_rate", "nonce": nn, "mac": "e" * 64,
                          "args": [], "kwargs": {}}).encode()
    st, _, _ = http(base + "/rpc", data=payload)
    check(st == 429, f"P6: اتصال جديد لا يتجاوز القفل ({st})")
    # حتى تحدّي جديد لا يفيد — القفل قبل التحقق
    st, _, _ = http(base + "/ping")
    st2, body2, _ = http(base + "/ping")
    nn2 = json.loads(body2).get("nonce") or ""
    payload = json.dumps({"fn": "tax_rate", "nonce": nn2,
                          "mac": net_sync._mac("ReviewNetPass9", nn2),
                          "args": [], "kwargs": {}}).encode()
    st3, _, _ = http(base + "/rpc", data=payload)
    check(st3 == 429, f"P6: حتى توقيع صحيح مقفل مؤقتاً ({st3})")
    net_sync._auth_fails.clear()
    net_sync.stop_server()
    print("OK: P6) القفل بالعنوان يصمد عبر الاتصالات")

    # ============================================================
    # P7) سجلات ورسائل أخطاء HTTP بلا تسريب
    # ============================================================
    import scanner_server
    scanner_server._rate.clear()
    scanner_server.SCAN_QUEUE.queue.clear()
    scanner_server.start()
    tok = scanner_server.TOKEN
    sbase = f"http://127.0.0.1:{scanner_server.PORT}"

    #403 (رمز خاطئ) و429 (معدل) و413 (حجم) — الجسم لا يحمل الرمز الحقيقي
    st, body, hdrs = http(sbase + "/scan", data=json.dumps({"code": "x"}).encode())
    check(st == 403 and tok.encode() not in body,
          f"P7:403 بلا تسريب الرمز ({st})")
    #429 عبر تجاوز المعدل (مع الرمز الصحيح في الرابط — لا يظهر في الرد)
    for i in range(31):
        st, body, _ = http(sbase + f"/scan?token={tok}",
                           data=json.dumps({"code": f"L{i:03d}"}).encode())
        if st == 429:
            break
    check(st == 429 and tok.encode() not in body,
          f"P7:429 بلا تسريب الرمز في الجسم ({st})")
    scanner_server._rate.clear()  # عدّاد نظيف لاختبار413 وحده
    s = socket.create_connection(("127.0.0.1", scanner_server.PORT), timeout=5)
    try:
        s.sendall(f"POST /scan?token={tok} HTTP/1.1\r\nHost: x\r\n"
                  f"Content-Length: 99999999\r\nConnection: close\r\n\r\n"
                  .encode())
        s.settimeout(5)
        buf = b""
        while True:
            try:
                c = s.recv(4096)
            except socket.timeout:
                break
            if not c:
                break
            buf += c
    finally:
        s.close()
    check(b"413" in buf.split(b"\r\n", 1)[0] and tok.encode() not in buf,
          "P7:413 بلا تسريب الرمز في الرد كاملاً")

    # سجلات صامتة + بلا print للرموز في كلا الخادمين
    for mod_name in ("scanner_server", "net_sync"):
        msrc = (ROOT / f"{mod_name}.py").read_text(encoding="utf-8")
        check('def log_message' in msrc and "log_message(self, fmt, *args):\n        return"
              in msrc.replace("\r\n", "\n"),
              f"P7: {mod_name}.log_message صامت")
        check(not re.search(r"print\s*\([^)]*(TOKEN|password|nonce|mac)",
                            msrc),
              f"P7: {mod_name} بلا print للرموز الحساسة")
    scanner_server._rate.clear()
    scanner_server.SCAN_QUEUE.queue.clear()
    scanner_server.stop()
    print("OK: P7) لا تسريب في السجلات/الأخطاء")

    # ============================================================
    # P8) تلخيص المصفوفة (P1/P2 يغطيانها)
    # ============================================================
    check(matrix["cashier_denied"] >= 8,
          f"P8: {matrix['cashier_denied']} رفض موظف عبر8 دوال")
    check(matrix["rpc_denied"] >= 24,
          f"P8: {matrix['rpc_denied']} رفض RPC (8 دوال×3 سياقات)")
    check(matrix["external_blocked"] >= 5,
          f"P8: {matrix['external_blocked']} مسار خارجي محجوب")
    print("OK: P8) مصفوفة الوصول الكاملة")

    # ============================================================
    # P9) توافق Android Scanner — العقد السابق
    # ============================================================
    scanner_server.start()
    tok = scanner_server.TOKEN
    sbase = f"http://127.0.0.1:{scanner_server.PORT}"

    st, body, hdrs = http(sbase + "/ping")
    check(st == 200 and json.loads(body) == {"ok": True},
          "P9: /ping = {'ok':true} كما كان")
    check((hdrs.get("Content-Type") or "").startswith("application/json"),
          "P9: /ping Content-Type JSON")

    code = "6139988776655"
    st, body, hdrs = http(sbase + f"/scan?token={tok}",
                          data=json.dumps({"code": code}).encode())
    check(st == 200 and json.loads(body) == {"ok": True},
          f"P9: POST /scan?token= + {{code}} → {{'ok':true}} ({body!r})")
    check((hdrs.get("Content-Type") or "").startswith("application/json"),
          "P9: /scan Content-Type JSON")
    check(scanner_server.poll_codes() == [code], "p9: الرمز يصل للطابور")

    # حقل البديل barcode (عقد قديم)
    st, body, _ = http(sbase + f"/scan?token={tok}",
                       data=json.dumps({"barcode": "9780201"}).encode())
    check(st == 200 and scanner_server.poll_codes() == ["9780201"],
          "P9: حقل barcode البديل مدعوم")

    # صفحة الهاتف بـ ?t= + مسار /scan.html
    st, body, _ = http(sbase + f"/?t={tok}")
    check(st == 200 and b"BarcodeDetector" in body and tok.encode() in body,
          "P9: صفحة الهاتف تعمل (BarcodeDetector + الرمز)")
    st, body, _ = http(sbase + f"/scan.html?t={tok}")
    check(st == 200 and tok.encode() in body, "P9: /scan.html مسار بديل محفوظ")

    # صيغة الرابط كما كانت
    url = scanner_server.scan_url()
    check(re.fullmatch(r"http://[\d.]+:8765/\?t=[A-Za-z0-9_-]+", url) is not None,
          f"P9: scan_url بنفس الصيغة ({url})")

    # دوال USB/ADB محفوظة (Android)
    check(all(callable(getattr(scanner_server, f)) for f in
              ("adb_reverse", "adb_devices", "adb_available",
               "usb_tether_ips", "lan_ip", "poll_codes", "stop")),
          "P9: دوال ADB/USB/lan محفوظة بالكامل")
    # النتيجة تُقرأ من قبل POS بالطريقة نفسها
    codes = scanner_server.poll_codes()
    check(isinstance(codes, list) and all(isinstance(c, str) for c in codes),
          "p9: poll_codes يعيد قائمة نصوص كما كان")

    scanner_server._rate.clear()
    scanner_server.SCAN_QUEUE.queue.clear()
    scanner_server.stop()
    print("OK: P9) توافق Android Scanner")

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
