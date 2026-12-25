#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""التدقيق الحرج (المرحلةF) — اختبار سجل audit_log.

S1) كتابة القاعدة: حقل/لقطة username/correlation_id/JSON · action إلزامي
S2) الجدول الغائب (قاعدة بلا0003): no-op بـFalse — لا إنشاء خارج المعمارية
S3) عمليات البيع: sale/invoice.return/invoice.delete داخل معاملتها
    (فشل البيع = تراجع **بلا قيد** — إثبات الـTx الواحد)
S4) مخزون/شراء/منتج: stock.adjust · purchase · product.create/update
S5) مستخدمون: user.create/update · كلمة مرور بلا مادة سرية · login ok/denied
S6) إعدادات حساسة: المفتاح يُدقَّق · القيمة لا تُسجَّل · غير الحساس بلا قيد
S7) استقلالية القيد عن حذف المستخدم (شرط4.12 — بلا FK)
S8) لا دوال حذف في audit · لا triggers على audit_log
S9) audit_event مستقل (نسخ/ترخيص/أحداث خارج DB)
S10) الصندوق: cash.open/move/close
S11) تجميع correlation_id (صفان بحدث واحد)
S12) الفشل داخل المعاملة = تراجع بلا قيد (لا قيد مُعلَّق لعملية فاشلة)

عزل: APPDATA=tempfile قبل import database · نسخة sqlite منفصلة لاختبار
الجدول الغائب (لا لمس قاعدة الاختبار الأساسية).
"""
import json
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_audit_")))

import database as db  # noqa: E402
import audit  # noqa: E402
import migrations  # noqa: E402

errors = []


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def ok(msg):
    print(f"OK: {msg}")


def audit_rows(**where):
    conn = db.get_conn()
    try:
        sql = "SELECT * FROM audit_log"
        args = []
        if where:
            sql += " WHERE " + " AND ".join(f"{k}=?" for k in where)
            args = list(where.values())
        rows = conn.execute(sql + " ORDER BY id", args).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def main():
    db.init_db()
    results = migrations.run_migrations(db.DB_PATH)
    check(not results.get("error") and not results.get("deferred"),
          f"الترحيلات بلا خطأ/تأجيل: تطبيق {len(results.get('applied', []))}")
    c0 = db.get_conn()
    try:
        has_audit = audit.table_ready(c0)
    finally:
        c0.close()
    check(has_audit, "0003: جدول audit_log جاهز")

    uid = db.upsert_user({"username": "auditor", "display_name": "مدقّق",
                          "role": "cashier", "permissions": "",
                          "password": "Passw0rd!"})

    # ================================================================
    # S1) كتابة القاعدة
    # ================================================================
    conn = db.get_conn()
    try:
        cid = audit.new_correlation_id()
        check(re.fullmatch(r"[0-9a-f]{32}", cid) is not None,
              "S1: correlation_id بطول32 hex")
        check(audit.audit(conn, "sale", entity="sales", entity_id="INV-1",
                          user_id=uid, after={"total": 10},
                          before={"total": 0}, correlation_id=cid) is True,
              "S1: الكتابة تُعيد True")
        conn.commit()
        try:
            audit.audit(conn, "")
            check(False, "S1: action فارغ لم يُرفض")
        except ValueError:
            check(True, "S1: action فارغ → ValueError")
        conn.rollback()
    finally:
        conn.close()
    rows = audit_rows(action="sale")
    check(len(rows) == 1, "S1: صف واحد")
    r = rows[0]
    check(r["username"] == "auditor", "S1: لقطة username وقت التنفيذ")
    check(r["correlation_id"] == cid, "S1: correlation_id محفوظ")
    check(json.loads(r["after_json"])["total"] == 10, "S1: after_json JSON")
    check(r["result"] == "ok", "S1: result=ok")
    check(r["device"] == "" and r["ip"] == "", "S1: حقول فارغة بلا اختراع")
    ok("S1) أساسيات القيد")

    # ================================================================
    # S2) الجدول الغائب → no-op
    # ================================================================
    tmp = Path(tempfile.mkdtemp()) / "legacy.db"
    lconn = sqlite3.connect(str(tmp))
    lconn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT)")
    lconn.execute("INSERT INTO users (id, username) VALUES (1,'u')")
    check(audit.audit(lconn, "sale") is False, "S2: بلا جدول → False")
    lconn.commit()
    tabs = {x[0] for x in lconn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    check(tabs == {"users"}, "S2: لا إنشاء خارج المعمارية (بلا audit_log)")
    lconn.close()
    ok("S2) القاعدة القديمة: no-op صريح بلا إنشاء")

    # ================================================================
    # S3) عمليات البيع داخل معاملتها
    # ================================================================
    db.upsert_product({"sku": "A1", "barcode": "6130000000011",
                       "name_ar": "أ", "name_fr": "A", "category_id": 1,
                       "price": 10, "cost": 5, "stock": 50,
                       "unit": "قطعة", "emoji": "📦"})
    pid = db.get_conn().execute(
        "SELECT id FROM products WHERE sku='A1'").fetchone()[0]
    db.get_conn().close()
    inv = db.save_sale(uid, [{"id": pid, "name": "أ", "qty": 2,
                              "price": 10, "cost": 5}],
                       20, 0, 0, 20, 20, 0, "cash")
    rows = [r for r in audit_rows(action="sale")
            if r["entity_id"] == inv]
    check(len(rows) == 1, "S3: sale قيد للفاتورة الجديدة")
    check(len(rows[0]["correlation_id"]) == 32, "S3: القيد له correlation_id")
    check(db.return_sale(inv) is True, "S3: إرجاع ناجح")
    rows = audit_rows(action="invoice.return")
    check(len(rows) == 1 and rows[0]["entity_id"] == inv,
          "S3: invoice.return قيد")
    # حذف: فاتورة مرتجعة مرفوضة — نبيع ونحذف
    inv2 = db.save_sale(uid, [{"id": pid, "name": "أ", "qty": 1,
                               "price": 10, "cost": 5}],
                        10, 0, 0, 10, 10, 0, "cash")
    check(db.delete_sale(inv2) is True, "S3: حذف ناجح")
    rows = audit_rows(action="invoice.delete")
    check(len(rows) == 1 and rows[0]["entity_id"] == inv2,
          "S3: invoice.delete قيد")
    ok("S3) بيع/إرجاع/حذف — كلها مُدقَّقة")

    # ================================================================
    # S3b) فشل داخل المعاملة = تراجع بلا قيد
    # ================================================================
    n_sale_rows = len(audit_rows(action="sale"))
    try:
        db.save_sale(uid, [{"id": pid, "name": "أ", "qty": 9999,
                            "price": 10, "cost": 5}],
                     99990, 0, 0, 99990, 99990, 0, "cash")
        check(False, "S3b: بيع فوق المتاح لم يُرفض")
    except ValueError:
        check(True, "S3b: مخزون غير كافٍ → رفض")
    check(len(audit_rows(action="sale")) == n_sale_rows,
          "S3b: لا قيد مُعلَّق لعملية تراجعت (Tx واحدة)")
    ok("S3b) الفشل = تراجع بلا أثر تدقيقي زائف")

    # ================================================================
    # S4) مخزون/شراء/منتج
    # ================================================================
    db.stock_adjust(pid, 5, "جرد", user_id=uid)
    check(len(audit_rows(action="stock.adjust")) == 1,
          "S4: stock.adjust قيد (+diff/new)")
    row = audit_rows(action="stock.adjust")[0]
    check(json.loads(row["after_json"])["diff"] == 5, "S4: تفاصيل التسوية")
    check(row["username"] == "auditor", "S4: لقطة مستخدم التسوية")
    db.save_purchase(None, [{"id": pid, "name": "أ", "qty": 3, "cost": 4}],
                     12, user_id=uid)
    check(len(audit_rows(action="purchase")) == 1, "S4: purchase قيد")
    db.upsert_product({"sku": "NEW1", "barcode": "6130000000012",
                       "name_ar": "جديد", "name_fr": "new",
                       "category_id": 1, "price": 5,
                       "cost": 2, "stock": 10, "unit": "قطعة",
                       "emoji": "🆕"})
    pid2 = db.get_conn().execute(
        "SELECT id FROM products WHERE sku='NEW1'").fetchone()[0]
    db.get_conn().close()
    check(any(r["entity_id"] == str(pid2)
              for r in audit_rows(action="product.create")),
          "S4: product.create قيد للمنتج الجديد")
    db.upsert_product({"sku": "NEW1", "barcode": "6130000000012",
                       "name_ar": "جديد", "name_fr": "new",
                       "category_id": 1, "price": 6,
                       "cost": 2, "stock": 12, "unit": "قطعة",
                       "emoji": "🆕"}, pid2)
    check(len(audit_rows(action="product.update")) == 1,
          "S4: product.update قيد")
    ok("S4) مخزون · شراء · منتج")

    # ================================================================
    # S5) مستخدمون + دخول
    # ================================================================
    check(len(audit_rows(action="user.create")) >= 1, "S5: user.create قيد")
    db.set_user_password(uid, "NewPass99!", must_change=False)
    row = [r for r in audit_rows(action="user.update")
           if json.loads(r["after_json"] or "{}").get("password_changed")]
    check(len(row) == 1, "S5: تغيير كلمة مرور قيد")
    blob = json.dumps(row[0], ensure_ascii=False)
    check("NewPass99!" not in blob and "$2b$" not in blob
          and "$2a$" not in blob,
          "S5: بلا مادة سرية في القيد (لا plaintext ولا hash)")
    db.deactivate_user(uid)
    check(any(json.loads(r["after_json"]).get("active") == 0
              for r in audit_rows(action="user.update")),
          "S5: تعطيل مستخدم قيد")
    # دخول (المستخدم معطّل الآن — ننشئ نشطاً)
    uid2 = db.upsert_user({"username": "doer", "display_name": "منفّذ",
                           "role": "cashier", "permissions": "",
                           "password": "OkPass123"})
    u = db.authenticate_user("doer", "OkPass123")
    check(u is not None, "S5: دخول ناجح")
    check(any(r["result"] == "ok" and r["username"] == "doer"
              for r in audit_rows(action="login")),
          "S5: login ok قيد")
    u = db.authenticate_user("doer", "WRONG")
    check(u is None, "S5: كلمة خاطئة مرفوضة")
    check(any(r["result"] == "denied" and r["username"] == "doer"
              for r in audit_rows(action="login")),
          "S5: login denied قيد (نتيجة)")
    u = db.authenticate_user("ghost", "x")
    check(u is None and any(r["result"] == "denied" and
                            r["username"] == "ghost"
                            for r in audit_rows(action="login")),
          "S5: مستخدم مجهول denied قيد")
    ok("S5) مستخدمون ودخول — بلا أسرار في القيد")

    # ================================================================
    # S6) إعدادات حساسة
    # ================================================================
    db.set_setting("net_password", "S3CRET-VALUE")
    rows = audit_rows(action="settings")
    check(len(rows) == 1, "S6: إعداد حساس قيد")
    check(json.loads(rows[0]["after_json"])["key"] == "net_password",
          "S6: المفتاح فقط")
    check("S3CRET-VALUE" not in json.dumps(rows[0], ensure_ascii=False),
          "S6: القيمة الحساسة غير مسجَّلة إطلاقاً")
    db.set_setting("print_thermal", "1")
    check(len(audit_rows(action="settings")) == 1,
          "S6: الإعداد غير الحساس بلا قيد (بلا ضجيج)")
    ok("S6) الإعدادات الحساسة: مفتاح بلا قيمة")

    # ================================================================
    # S7) استقلالية القيد عن حذف المستخدم
    # ================================================================
    n_before = len(audit_rows())
    dconn = db.get_conn()
    try:
        dconn.execute("DELETE FROM users WHERE id=?", (uid2,))
        dconn.commit()
    finally:
        dconn.close()
    check(len(audit_rows()) == n_before, "S7: حذف المستخدم لم يحذف القيد")
    check(any(r["username"] == "doer" for r in audit_rows(action="login")),
          "S7: لقطة الاسم باقية بعد الحذف")
    ok("S7) لا FK → القيد يبقى بعد حذف المستخدم (4.12)")

    # ================================================================
    # S8) لا حذف · لا triggers
    # ================================================================
    check(not hasattr(audit, "delete") and not hasattr(audit, "purge"),
          "S8: لا دوال حذف في وحدة audit")
    conn = db.get_conn()
    trig = conn.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' "
        "AND tbl_name='audit_log'").fetchone()[0]
    conn.close()
    check(trig == 0, "S8: لا triggers على audit_log (0003)")
    ok("S8) السجل غير قابل للحذف بالتصميم")

    # ================================================================
    # S9) audit_event مستقل
    # ================================================================
    check(db.audit_event("backup", entity="backup", entity_id="x.db",
                         user_id=uid, after={"file": "x.db"}) is True,
          "S9: audit_event يكتب (معاملة مستقلة)")
    check(db.audit_event("tpe.payment", entity="sales", entity_id="INV-9",
                         after={"state": "approved"}) is True,
          "S9: حدث TPE يُدقَّق")
    ok("S9) audit_event مستقل للنسخ/الترخيص/TPE")

    # ================================================================
    # S10) الصندوق
    # ================================================================
    db.close_session(0)   # إغلاق أي جلسة سابقة
    sid = db.open_session(uid, 100)
    check(sid and len(audit_rows(action="cash.open")) >= 1, "S10: cash.open")
    db.cash_move("out", 10, "مصروف اختبار", user_id=uid)
    check(len(audit_rows(action="cash.move")) >= 1, "S10: cash.move")
    check(db.close_session(150) is True, "S10: إغلاق ناجح")
    check(len(audit_rows(action="cash.close")) >= 1, "S10: cash.close")
    ok("S10) جلسات وحركات الصندوق مُدقَّقة")

    # ================================================================
    # S11) تجميع correlation_id
    # ================================================================
    conn = db.get_conn()
    try:
        g = audit.new_correlation_id()
        audit.audit(conn, "sale", entity="sales", entity_id="A",
                    correlation_id=g)
        audit.audit(conn, "sale", entity="sales", entity_id="B",
                    correlation_id=g)
        conn.commit()
    finally:
        conn.close()
    grouped = [r for r in audit_rows(action="sale")
               if r["correlation_id"] == g]
    check(len(grouped) == 2, "S11: حدثان بـ correlation_id واحد (4.10)")
    ok("S11) تجميع صفوف العملية الواحدة")

    # ================================================================
    # S12) فجوات §6: حذف منتج · نسخ · استعادة
    # ================================================================
    pid = db.upsert_product({"sku": "AUD12", "barcode": "6130000000912",
                             "name_ar": "منتج تدقيق", "name_fr": "aud",
                             "category_id": 1, "price": 5, "cost": 2,
                             "stock": 10, "unit": "قطعة", "emoji": "x"})
    db.delete_product(pid, user_id=uid)
    rows = audit_rows(action="product.delete")
    check(len(rows) >= 1 and str(rows[-1]["entity_id"]) == str(pid)
          and rows[-1]["user_id"] == uid,
          "S12: product.delete بمستخدم وكيان")
    n_before = len(audit_rows(action="product.delete"))
    try:
        db.delete_product(999999999)
        check(False, "S12: حذف منتج غائب لم يُرفض")
    except ValueError:
        check(True, "S12: حذف منتج غائب → ValueError")
    check(len(audit_rows(action="product.delete")) == n_before,
          "S12: الفشل بلا قيد مضلل (حذف غائب)")

    bak = Path(os.environ["APPDATA"]) / "ALASIL" / "s12_backup.sqlite3"
    db.backup_db(bak)
    check(bak.exists() and len(audit_rows(action="db.backup")) >= 1,
          "S12: db.backup مُدقَّق والنسخة موجودة")
    db.restore_db(bak)
    check(len(audit_rows(action="db.restore")) >= 1,
          "S12: db.restore مُدقَّق بعد الاستعادة")
    try:
        db.restore_db(Path(os.environ["APPDATA"]) / "missing.sqlite3")
        check(False, "S12: استعادة ملف مفقود لم تُرفض")
    except Exception:
        check(True, "S12: استعادة ملف مفقود مرفوضة")
    ok("S12) حذف المنتج والنسخ/الاستعادة مُدقَّقة")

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
