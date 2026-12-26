#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""الأمن — §9 (بوابة العمليات الإدارية) + §10 (الشبكة) + §11 (Scanner).

§9) صلاحيات في طبقة العمليات لا الواجهة فقط:
   - بلا جلسة = توافق كامل (اختبارات/أدوات) · موظف عادي = PermissionError
   - مدير = يمر · الموظف على حسابه الشخصي = يمر · حسابات العملاء دون تغيير
§10) net_sync: بلا افتراضي123456 · تحدٍّ+HMAC (منع Replay) · rate limit ·
   سقف حجم · مفاتيح حساسة ممنوعة · allowlist/BLOCK · بلا تسريب سجلات
§11) scanner: حماية الرمز (?t=) · بلا CORS عابر · سقف8KB · تحقق المدخلات ·
   منع تكرار · rate limit · طابور محدود · /i/ محمي · عقد Android محفوظ

isolated: APPDATA=tempfile · منافذ مؤقتة · بلا قواعد عميل.
"""
import json
import os
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_sec_")))

import database as db  # noqa: E402
import migrations  # noqa: E402

errors = []


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def http(url, data=None, timeout=5, method=None):
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Content-Type": "application/json"} if data is not None else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def raw_overpost(host, port, path, huge_len):
    """إرسال رأس Content-Length ضخم بلا جسم (اختبار سقف الحجم)."""
    s = socket.create_connection((host, port), timeout=5)
    try:
        s.sendall(
            f"POST {path} HTTP/1.1\r\nHost: {host}\r\n"
            f"Content-Length: {huge_len}\r\nConnection: close\r\n\r\n"
            .encode())
        s.settimeout(5)
        buf = b""
        while True:
            try:
                chunk = s.recv(4096)
            except socket.timeout:
                break
            if not chunk:
                break
            buf += chunk
            if b"\r\n\r\n" in buf:
                break
        return buf.split(b"\r\n", 1)[0].decode("latin-1", "replace")
    finally:
        s.close()


def main():
    db.init_db()
    migrations.run_migrations(db.DB_PATH)

    # ============================================================
    # §9) بوابة العمليات الإدارية في طبقة العمليات
    # ============================================================
    # (أ) بلا جلسة = توافق (سلوك اليوم لا يتغير)
    db.set_current_user(None)
    uid = db.upsert_user({"username": "guard_a", "display_name": "أ",
                          "role": "cashier", "permissions": "pos",
                          "password": "Passw0rd!1"})
    check(uid, "§9: بلا جلسة → upsert_user يعمل (توافق)")
    db.deactivate_user(uid)
    db.set_user_password(uid, "Passw0rd!2", must_change=False)
    check(True, "§9: بلا جلسة → عمليات المستخدمين تعمل (توافق)")

    # (ب) جلسة موظف عادي = رفض في طبقة العمليات (لا الواجهة)
    db.set_current_user({"id": 999, "username": "emp",
                         "role": "cashier", "permissions": "pos"})
    for fn, kwargs, label in [
        (db.upsert_user, {"data": {"username": "hacker", "display_name": "x",
                                   "role": "admin", "permissions": "all"}},
         "إنشاء مستخدم"),
        (db.deactivate_user, {"uid": uid}, "تعطيل مستخدم"),
        (db.clear_demo_data, {"admin_user_id": 1}, "مسح تجريبي"),
        (db.restore_db, {"src": Path(os.environ["APPDATA"]) / "nope.sqlite3"},
         "استعادة"),
        (db.apply_business_type, {"bt_id": "x", "admin_user_id": 1},
         "تغيير قاعدة البيانات"),
        (db.set_setting, {"key": "net_password", "value": "abcdefgh"},
         "إعداد شبكة حساس"),
    ]:
        try:
            fn(**kwargs)
            check(False, f"§9: موظف عادي نفّذ {label} (يجب رفض)")
        except PermissionError:
            check(True, f"§9: موظف عادي مرفوض في طبقة العمليات: {label}")
        except TypeError as e:
            check(False, f"§9: {label} — TypeError: {e}")
    # حسابه الشخصي مسموح
    try:
        db.set_user_password(999, "SelfPass99", must_change=False)
        check(True, "§9: الموظف يغيّر كلمة مروره الخاصة")
    except PermissionError:
        check(False, "§9: تغيير كلمة المرور الشخصية مرفوض (زائد)")
    # إعداد غير حساس مسموح (تشغيل عادي)
    db.set_setting("tax_rate", "0.19")
    check(True, "§9: الإعدادات غير الحساسة تعمل للجميع")

    # (ج) جلسة مدير = يمر
    db.set_current_user({"id": 1, "username": "admin", "role": "admin"})
    u2 = db.upsert_user({"username": "guard_b", "display_name": "ب",
                         "role": "cashier", "permissions": "pos"})
    check(u2, "§9: جلسة مدير → upsert_user يعمل")
    db.set_current_user(None)

    # (د) حسابات العملاء الحالية دون أي تغيير (بلا Migration)
    conn = db.get_conn()
    cust_cols = [r[1] for r in conn.execute(
        "PRAGMA table_info(customers)").fetchall()]
    user_cols = [r[1] for r in conn.execute(
        "PRAGMA table_info(users)").fetchall()]
    conn.close()
    check("debt" in cust_cols and "must_change_pw" in user_cols,
          "§9: مخططات العملاء/المستخدمين بلا تغيير (لا Migration)")
    check(len(cust_cols) > 0 and len(user_cols) > 0,
          "§9: الجداول موجودة كما كانت")
    print("OK: §9) بوابة العمليات الإدارية")

    # ============================================================
    # §10) net_sync
    # ============================================================
    import net_sync

    db.set_setting("net_mode", "local")
    db.set_setting("net_password", "")          # بلا كلمة = بلا خادم
    db.set_setting("net_port", "19876")
    ok, msg = net_sync.start_server()
    check(not ok and "8 أحرف" in str(msg),
          f"§10: بلا كلمة سر قوية → بلا خادم ({msg})")
    db.set_setting("net_password", "1234")      # ضعيفة
    ok, msg = net_sync.start_server()
    check(not ok, "§10: كلمة أقصر من8 أحرف مرفوضة")
    db.set_setting("net_password", "Str0ngNetPass!")
    ok, port = net_sync.start_server()
    check(ok and int(port) == 19876, f"§10: خادم يبدأ بكلمة قوية (port={port})")

    base = f"http://127.0.0.1:{port}"

    # نجاح مصادق (حدٍّ + HMAC)
    st, body = http(base + "/ping")
    nonce = json.loads(body).get("nonce") or ""
    check(st == 200 and len(nonce) >= 20, "§10: /ping يقدّم تحدّياً")
    mac = net_sync._mac("Str0ngNetPass!", nonce)
    payload = json.dumps({"fn": "tax_rate", "args": [], "kwargs": {},
                          "nonce": nonce, "mac": mac}).encode()
    st, body = http(base + "/rpc", data=payload)
    data = json.loads(body)
    check(st == 200 and data.get("ok") is True,
          f"§10: مصادقة صحيحة (حدٍّ+HMAC) → نجاح ({data})")

    # منع Replay: إعادة نفس الطلب بنفس التحدّي
    st, body = http(base + "/rpc", data=payload)
    data = json.loads(body)
    check(st in (403, 429) and data.get("ok") is False,
          f"§10: Replay بنفس التحدّي مرفوض ({st})")

    # المخطط القديم (كلمة سر ثابتة في الطلب) مرفوض
    legacy = json.dumps({"fn": "tax_rate", "args": [], "kwargs": {},
                         "password": net_sync._hash("Str0ngNetPass!")}).encode()
    st, body = http(base + "/rpc", data=legacy)
    check(st == 403, f"§10: مخطط كلمة السر الثابتة القديم مرفوض ({st})")

    # MAC خاطئ
    st2, body2 = http(base + "/ping")
    n2 = json.loads(body2).get("nonce") or ""
    bad = json.dumps({"fn": "tax_rate", "nonce": n2,
                      "mac": "0" * 64, "args": [], "kwargs": {}}).encode()
    st, body = http(base + "/rpc", data=bad)
    check(st == 403, f"§10: MAC خاطئ مرفوض ({st})")

    # مفتاح حساس عبر get_setting ممنوع
    st, body2 = http(base + "/ping")
    n3 = json.loads(body2).get("nonce") or ""
    req = json.dumps({"fn": "get_setting", "args": ["net_password"],
                      "kwargs": {}, "nonce": n3,
                      "mac": net_sync._mac("Str0ngNetPass!", n3)}).encode()
    st, body = http(base + "/rpc", data=req)
    check(st == 403 and "حساس" in body.decode("utf-8", "replace"),
          f"§10: get_setting(net_password) ممنوع ({st})")

    # دالة محظورة
    st, body2 = http(base + "/ping")
    n4 = json.loads(body2).get("nonce") or ""
    req = json.dumps({"fn": "set_setting", "args": ["net_password", "x"],
                      "kwargs": {}, "nonce": n4,
                      "mac": net_sync._mac("Str0ngNetPass!", n4)}).encode()
    st, body = http(base + "/rpc", data=req)
    check(st == 403, f"§10: BLOCK list (set_setting) مرفوض ({st})")

    # حجم الطلب
    head = raw_overpost("127.0.0.1", port, "/rpc", 99_000_000)
    check("413" in head, f"§10: سقف حجم الطلب413 ({head})")

    # دالة عبر الواجهة العامة rpc()
    net_sync.configure_client()
    db.set_setting("net_host", "127.0.0.1")
    val = net_sync.rpc("tax_rate")
    check(isinstance(val, (int, float)),
          f"§10: rpc() الكامل يعمل عبر الحدٍّ+HMAC (tax_rate={val})")

    # Rate Limiting (آخر شيء — القفل يمنع الاتصال التالي)
    got429 = False
    for i in range(AUTH_TRIES := 14):
        st, body2 = http(base + "/ping")
        nn = json.loads(body2).get("nonce") or ""
        bad = json.dumps({"fn": "tax_rate", "nonce": nn, "mac": "f" * 64,
                          "args": [], "kwargs": {}}).encode()
        st, body = http(base + "/rpc", data=bad)
        if st == 429:
            got429 = True
            break
    check(got429, "§10: Rate Limiting →429 بعد محاولات فاشلة متكررة")
    net_sync._auth_fails.clear()   # إلغاء القفل قبل أي استخدام لاحق
    net_sync.stop_server()
    print("OK: §10) الشبكة")

    # ============================================================
    # §11) scanner_server
    # ============================================================
    import scanner_server

    scanner_server._rate.clear()
    scanner_server.SCAN_QUEUE.queue.clear()
    scanner_server._last_code.update({"code": "", "ts": 0.0})
    url = scanner_server.start()
    tok = scanner_server.TOKEN
    check(tok and len(tok) >= 16 and "?t=" in url,
          f"§11: رمز مسح قوي في الرابط ({url[-24:]})")
    sbase = f"http://127.0.0.1:{scanner_server.PORT}"

    # حماية الرمز: بلا t = لا يُسلَّم الرمز
    st, body = http(sbase + "/")
    check(st == 200 and tok.encode() not in body,
          "§11: الصفحة بلا ?t= لا تحمل الرمز")
    st, body = http(sbase + f"/?t={tok}")
    check(st == 200 and tok.encode() in body,
          "§11: الصفحة بـ ?t= صحيح تحمل الرمز (توافق Android)")
    st, body = http(sbase + "/?t=WRONG")
    check(tok.encode() not in body, "§11: ?t= خاطئ لا يسلّم الرمز")

    # CORS عابر مرفوض
    st, body = http(sbase + f"/?t={tok}")
    req = urllib.request.Request(sbase + f"/?t={tok}")
    with urllib.request.urlopen(req, timeout=5) as r:
        acao = r.headers.get("Access-Control-Allow-Origin")
    check(acao is None, f"§11: بلا Access-Control-Allow-Origin ({acao})")

    # /i/ محمي بالرمز
    st, body = http(sbase + "/i/INV-00000001")
    check(st == 403, f"§11: عرض فاتورة بلا رمز →403 ({st})")
    st, body = http(sbase + f"/i/INV-00000001?t={tok}")
    check(st != 403, f"§11: عرض فاتورة بالرمز لا يُرفض403 ({st})")

    # POST بلا رمز →403 (العقد محفوظ: /scan?token= + {code})
    st, body = http(sbase + "/scan", data=json.dumps({"code": "X1"}).encode())
    check(st == 403, f"§11: مسح بلا رمز →403 ({st})")
    st, body = http(sbase + f"/scan?token={tok}",
                    data=json.dumps({"code": "6130001"}).encode())
    check(st == 200 and scanner_server.poll_codes() == ["6130001"],
          "§11: عقد المسح محفوظ (token في query + JSON code)")

    # نفس الرمز مجدداً فوراً = مكرر (لا طابور جديد)
    st, body = http(sbase + f"/scan?token={tok}",
                    data=json.dumps({"code": "6130001"}).encode())
    check(st == 200 and b"dup" in body and scanner_server.poll_codes() == [],
          "§11: منع الطلبات المكررة (نفس الرمز خلال نافذة)")

    # تحقق المدخلات
    st, body = http(sbase + f"/scan?token={tok}",
                    data=json.dumps({"code": "A" * 100}).encode())
    check(st == 400, f"§11: رمز أطول من64 مرفوض ({st})")
    st, body = http(sbase + f"/scan?token={tok}",
                    data=json.dumps({"code": "bad\x00code"}).encode())
    check(st == 400, f"§11: محارف تحكم مرفوضة ({st})")
    st, body = http(sbase + f"/scan?token={tok}", data=b"not-json")
    check(st == 400, f"§11: جسم تالف →400 ({st})")

    # سقف حجم الطلب
    head = raw_overpost("127.0.0.1", scanner_server.PORT,
                        f"/scan?token={tok}", 99_000_000)
    check("413" in head, f"§11: سقف حجم الطلب413 ({head})")

    # طابور محدود
    for i in range(scanner_server.QUEUE_CAP):
        scanner_server.SCAN_QUEUE.put(f"FILL{i}")
    st, body = http(sbase + f"/scan?token={tok}",
                    data=json.dumps({"code": "OVERFLOW"}).encode())
    check(st == 429, f"§11: الطابور الممتلئ →429 ({st})")
    scanner_server.SCAN_QUEUE.queue.clear()

    # Rate Limiting (POST)
    got429 = False
    for i in range(40):
        st, body = http(sbase + f"/scan?token={tok}",
                        data=json.dumps({"code": f"R{i:03d}"}).encode())
        if st == 429:
            got429 = True
            break
    check(got429, "§11: Rate Limiting للمسح →429")

    # التوافق: دوال Android/USB/ADB محفوظة
    check(callable(scanner_server.adb_reverse)
          and callable(scanner_server.usb_tether_ips)
          and callable(scanner_server.poll_codes),
          "§11: عقد Android/ADB/USB محفوظ (دوال موجودة)")
    scanner_server._rate.clear()
    scanner_server.SCAN_QUEUE.queue.clear()
    scanner_server.stop()
    print("OK: §11) Scanner")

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
