#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""طبقة تشغيل المخازن (المرحلةC) — اختبار وحدات ERP.

S1) مخازن: إنشاء · كود مكرر مرفوض · لا تعطيل MAIN
S2) أرصدة: MAIN يظهر مع المنتج · extra يبدأ بصفر
S3) تحويل MAIN↔extra: اعتماد · منع سالب · products.stock ≡ MAIN بعد كل
    خطوة (§7.2) · منع إعادة الإرسال · منع نفس المخزن (شرط4.4)
S4) extra↔extra: لا لمس products.stock (المخزون خارج MAIN فقط)
S5) جرد: جلسة + بنود (system/actual/diff) + اعتماد يطبّق الفرق فوراً ·
    إعادة اعتماد مرفوضة
S6) أوامر شراء: إنشاء · استلام كامل/جزئي · شرط4.9 (لا تجاوز المتبقي) ·
    شرط4.7 (سند بلا تكرار) · دين مورّد · حالة partial→received
S7) تدقيق: warehouse.create · transfer.send · inventory.approve ·
    purchase.order · purchase.receive
S8) جدول غائب → رسالة صريحة (بلا إنشاء خارج المعمارية)
S9) reconcile_stock = صفر فروقات بعد كل السيناريوهات

isolated: APPDATA=tempfile قبل import database · ترحيلات0000–0010 معزولة.
"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_whops_")))

import database as db  # noqa: E402
import migrations  # noqa: E402
import warehouses as wh  # noqa: E402

errors = []


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def ok(msg):
    print(f"OK: {msg}")


def main_row(pid):
    conn = db.get_conn()
    try:
        r = conn.execute(
            "SELECT qty FROM warehouse_stock WHERE warehouse_id="
            "(SELECT id FROM warehouses WHERE code='MAIN') AND product_id=?",
            (pid,)).fetchone()
        p = conn.execute("SELECT stock FROM products WHERE id=?",
                         (pid,)).fetchone()
        return (float(r[0]) if r else None), float(p[0])
    finally:
        conn.close()


def audit_n(action):
    conn = db.get_conn()
    try:
        return conn.execute("SELECT COUNT(*) FROM audit_log WHERE action=?",
                            (action,)).fetchone()[0]
    finally:
        conn.close()


def main():
    db.init_db()
    res = migrations.run_migrations(db.DB_PATH)
    check(not res.get("error") and not res.get("deferred"),
          f"الترحيلات0000–0010: {len(res.get('applied', []))} طُبِّقت")

    uid = 1
    uname = "admin"

    # ================================================================
    # S1/S2) مخازن + أرصدة
    # ================================================================
    wid_extra = wh.create_warehouse("STO-1", "مخزن الفرع", user_id=uid)
    check(wid_extra > 0, "S1: إنشاء مخزن إضافي")
    try:
        wh.create_warehouse("sto-1", "مكرر")
        check(False, "S1: كود مكرر لم يُرفض")
    except ValueError:
        check(True, "S1: كود مكرر → ValueError")
    _c = db.get_conn()
    try:
        main_id = wh.get_main_id(_c)
    finally:
        _c.close()
    try:
        wh.set_warehouse_active(main_id, False)
        check(False, "S1: تعطيل MAIN لم يُمنع")
    except ValueError:
        check(True, "S1: لا تعطيل للمخزن الرئيسي")
    check(wh.set_warehouse_active(wid_extra, False) is True, "S1: تعطيل extra")
    wh.set_warehouse_active(wid_extra, True)
    whs = wh.list_warehouses()
    check(len(whs) == 2 and any(w["code"] == "MAIN" for w in whs),
          "S1: قائمة المخازن (MAIN + extra)")

    db.upsert_product({"sku": "W1", "barcode": "6130000000101",
                       "name_ar": "منتج مخازن", "name_fr": "wh p",
                       "category_id": 1, "price": 10, "cost": 5,
                       "stock": 40, "unit": "قطعة", "emoji": "📦"})
    conn = db.get_conn()
    pid = conn.execute("SELECT id FROM products WHERE sku='W1'").fetchone()[0]
    conn.close()
    bal = wh.warehouse_balances(product_id=pid)
    check(any(b["warehouse_code"] == "MAIN" and b["qty"] == 40 for b in bal),
          "S2: رصيد MAIN = products.stock")
    check(any(b["warehouse_code"] == "STO-1" for b in bal) is False,
          "S2: extra بلا صف (لا اختلاق أرصدة)")
    ok("S1–S2) مخازن وأرصدة")

    # ================================================================
    # S3) تحويل MAIN→extra (مع انتهاك السالب)
    # ================================================================
    t1 = wh.create_transfer(main_id, wid_extra,
                            [{"id": pid, "qty": 15}],
                            user_id=uid, username=uname, note="نقل أولي")
    check(t1.startswith("TRF-"), f"S3: مسودة تحويل {t1}")
    check(wh.send_transfer(t1, user_id=uid, username=uname) is True,
          "S3: إرسال ناجح")
    m_row, p_stock = main_row(pid)
    check(abs(p_stock - 25) < 1e-9 and m_row is not None
          and abs(m_row - p_stock) < 1e-9,
          f"S3: MAIN−15 و products≡MAIN (p={p_stock} m={m_row})")
    check(wh.warehouse_balances(wid_extra, pid)[0]["qty"] == 15,
          "S3: extra +15")
    try:
        wh.send_transfer(t1)
        check(False, "S3: إعادة إرسال لم تُمنع")
    except ValueError:
        check(True, "S3: إعادة إرسال ممنوعة (بلا ازدواج)")
    # رصيد غير كافٍ → بلا أي تغيير
    p_before = main_row(pid)[1]
    try:
        t2 = wh.create_transfer(main_id, wid_extra, [{"id": pid, "qty": 999}])
        wh.send_transfer(t2)
        check(False, "S3: تحويل فوق المتاح لم يُرفض")
    except ValueError as e:
        check("رصيد" in str(e), "S3: رصيد غير كافٍ → رسالة صريحة")
    check(main_row(pid)[1] == p_before, "S3: لا تغيير عند الرفض")
    try:
        wh.create_transfer(main_id, main_id, [{"id": pid, "qty": 1}])
        check(False, "S3: نفس المخزن لم يُرفض")
    except ValueError:
        check(True, "S3: شرط4.4 منع نفس المخزن")
    # extra→MAIN يعيد الرصيد للماستر
    t3 = wh.create_transfer(wid_extra, main_id, [{"id": pid, "qty": 5}],
                            user_id=uid, username=uname)
    wh.send_transfer(t3, user_id=uid, username=uname)
    m_row, p_stock = main_row(pid)
    check(abs(p_stock - 30) < 1e-9 and abs(m_row - p_stock) < 1e-9,
          f"S3: extra→MAIN +5 و≡ (p={p_stock})")
    ok("S3) تحويلات مع انتهاك السالب ومرآة إلزامية")

    # ================================================================
    # S4) extra↔extra بلا لمس الماستر
    # ================================================================
    wid2 = wh.create_warehouse("STO-2", "مخزن ثانٍ", user_id=uid)
    p_before = main_row(pid)[1]
    t4 = wh.create_transfer(wid_extra, wid2, [{"id": pid, "qty": 10}],
                            user_id=uid, username=uname)
    wh.send_transfer(t4, user_id=uid, username=uname)
    check(main_row(pid)[1] == p_before, "S4: products.stock لم يلمسه")
    check(wh.warehouse_balances(wid_extra, pid)[0]["qty"] == 0,
          "S4: مصدر extra صار0")
    check(wh.warehouse_balances(wid2, pid)[0]["qty"] == 10,
          "S4: وجهة extra =10")
    m_row, _ = main_row(pid)
    check(abs(m_row - p_before) < 1e-9, "S4: MAIN مرآة سليمة")
    ok("S4) extra↔extra معزول عن الماستر")

    # ================================================================
    # S5) جرد
    # ================================================================
    sno = wh.create_inventory(None, note="جرد رئيسي", user_id=uid,
                              username=uname)
    check(sno.startswith("CNT-"), f"S5: جلسة {sno}")
    # النظام30 · المعدود28 → diff=−2
    wh.add_inventory_item(sno, pid, 28)
    items = db.get_conn().execute(
        "SELECT system_qty, actual_qty, diff FROM inventory_session_items "
        "WHERE session_id=(SELECT id FROM inventory_sessions WHERE "
        "session_no=?)", (sno,)).fetchall()
    db.get_conn().close()
    check(len(items) == 1 and items[0]["system_qty"] == 30
          and items[0]["diff"] == -2, "S5: system/actual/diff صحيحة")
    check(wh.approve_inventory(sno, user_id=uid, username=uname) is True,
          "S5: اعتماد الجرد")
    m_row, p_stock = main_row(pid)
    check(abs(p_stock - 28) < 1e-9 and abs(m_row - p_stock) < 1e-9,
          f"S5: الفرق طُبّق فوراً (p={p_stock})")
    try:
        wh.approve_inventory(sno)
        check(False, "S5: إعادة اعتماد لم تُمنع")
    except ValueError:
        check(True, "S5: إعادة اعتماد ممنوعة")
    ok("S5) جرد يُعدّل المخزون فوراً بمعاملة واحدة")

    # ================================================================
    # S6) أوامر شراء
    # ================================================================
    conn = db.get_conn()
    try:
        cur = conn.execute(
            "INSERT INTO suppliers (name, phone) VALUES ('مورّد اختبار','0555')")
        sup = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    try:
        wh.create_purchase_order(sup, [{"id": pid, "qty": 0, "cost": 4}])
        check(False, "S6: كمية صفر لم تُرفض")
    except ValueError:
        check(True, "S6: كمية موجبة إلزامية")
    po = wh.create_purchase_order(sup, [
        {"id": pid, "name": "منتج مخازن", "qty": 20, "cost": 4}],
        user_id=uid, note="طلب أولي")
    check(po.startswith("PO-"), f"S6: أمر شراء {po}")
    # استلام جزئي12
    conn = db.get_conn()
    it_id = conn.execute(
        "SELECT id FROM purchase_order_items WHERE po_id="
        "(SELECT id FROM purchase_orders WHERE po_no=?)", (po,)).fetchone()[0]
    debt0 = conn.execute("SELECT debt FROM suppliers WHERE id=?",
                         (sup,)).fetchone()[0]
    conn.close()
    r1 = wh.receive_po(po, qtys={it_id: 12}, user_id=uid, username=uname)
    check(r1.startswith("RCPT-"), "S6: سند استلام جزئي")
    conn = db.get_conn()
    st = conn.execute("SELECT status FROM purchase_orders WHERE po_no=?",
                      (po,)).fetchone()[0]
    debt1 = conn.execute("SELECT debt FROM suppliers WHERE id=?",
                         (sup,)).fetchone()[0]
    conn.close()
    check(st == "partial", f"S6: الحالة partial ({st})")
    check(abs(debt1 - debt0 - 48) < 1e-9, "S6: دين المورّد +48 (12×4)")
    m_row, p_stock = main_row(pid)
    check(abs(p_stock - 40) < 1e-9 and abs(m_row - p_stock) < 1e-9,
          f"S6: المخزون +12 داخل MAIN و≡ (p={p_stock})")
    # تجاوز المتبقي (شرط4.9)
    try:
        wh.receive_po(po, qtys={it_id: 99})
        check(False, "S6: تجاوز4.9 لم يُرفض")
    except ValueError as e:
        check("4.9" in str(e), "S6: شرط4.9 برسالة صريحة")
    # استلام المتبقي → received + منع إعادة
    wh.receive_po(po, user_id=uid, username=uname)
    conn = db.get_conn()
    st = conn.execute("SELECT status FROM purchase_orders WHERE po_no=?",
                      (po,)).fetchone()[0]
    conn.close()
    check(st == "received", f"S6: الاستلام الكامل → received ({st})")
    try:
        wh.receive_po(po)
        check(False, "S6: استلام بعد الاكتمال لم يُمنع")
    except ValueError:
        check(True, "S6: لا استلام بعد received")
    m_row, p_stock = main_row(pid)
    # 40 −15 +5 −2(جرد) +12 +8 = 48
    check(abs(p_stock - 48) < 1e-9, f"S6: إجمالي بعد كل الحركات (p={p_stock})")
    ok("S6) أوامر شراء: جزئي/كامل · 4.7/4.9 · دين مورّد")

    # ================================================================
    # S7) تدقيق العمليات
    # ================================================================
    check(audit_n("warehouse.create") >= 2, "S7: warehouse.create مُدقَّق")
    check(audit_n("stock.transfer.send") >= 3, "S7: transfer.send مُدقَّق")
    check(audit_n("inventory.approve") == 1, "S7: inventory.approve مُدقَّق")
    check(audit_n("purchase.order") == 1, "S7: purchase.order مُدقَّق")
    check(audit_n("purchase.receive") >= 2, "S7: purchase.receive مُدقَّق")
    ok("S7) كل العمليات الحرجة في audit_log")

    # ================================================================
    # S8) جدول غائب → رسالة صريحة بلا إنشاء
    # ================================================================
    tmp = Path(tempfile.mkdtemp()) / "noerp.db"
    lc = sqlite3.connect(str(tmp))
    try:
        wh._require_table(lc, "stock_transfers")
        check(False, "S8: غياب الجدول لم يُرفع")
    except RuntimeError as e:
        check("الترحيلات" in str(e), "S8: رسالة صريحة تشغّل الترحيلات")
    tabs = {x[0] for x in lc.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    check("stock_transfers" not in tabs, "S8: لا إنشاء جدول في ملف غريب")
    lc.close()
    ok("S8) الجداول من الترحيلات وحدها (لا0011)")

    # ================================================================
    # S9) مطابقة نهائية
    # ================================================================
    _c = db.get_conn()
    try:
        rep = wh.reconcile_stock(_c)
    finally:
        _c.close()
    check(rep["diff_count"] == 0,
          f"S9: صفر فروقات products↔MAIN ({rep['diff_count']})")
    ok("S9) الاتساق محفوظ بعد كل السيناريوهات")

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
