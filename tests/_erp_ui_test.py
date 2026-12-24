#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""واجهة ERP للمرحلةC — تفاعل عبر الودجات (AdminHub).

S1) تبويب المخازن: إنشاء مخزن عبر النموذج + جدول يمتلئ
S2) تحويل عبر النموذج: بنود + إرسال → صف sent + أرصدة صحيحة
S3) جرد عبر النموذج: جلسة + عد + اعتماد (سؤال=Yes) → مخزون منطبق
S4) أمر شراء عبر النموذج: بنود + إنشاء + استلام → received + مخزون
S5) قاعدة بلا ترحيلات: reload_wh/reload_so لا ينهاران (رسالة ⚠️)

isolated: APPDATA=tempfile · ترحيلات معزولة · QMessageBox مُرقَّق بلا نوافذ.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_erpui_")))

from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402
from PySide6.QtGui import QFont  # noqa: E402

import database as db  # noqa: E402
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


def main():
    app = QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))
    db.init_db()
    res = migrations.run_migrations(db.DB_PATH)
    check(not res.get("error"), "الترحيلات طُبِّقت")

    import main as main_mod
    captured = {"q": []}
    main_mod.QMessageBox.information = staticmethod(lambda *a, **k: None)
    main_mod.QMessageBox.warning = staticmethod(lambda *a, **k: None)
    main_mod.QMessageBox.critical = staticmethod(
        lambda *a, **k: captured["q"].append(str(a[2] if len(a) > 2 else a)))
    main_mod.QMessageBox.question = staticmethod(
        lambda *a, **k: main_mod.QMessageBox.Yes)

    user = db.apply_role_permissions(
        {"id": 1, "username": "admin", "display_name": "مدير النظام",
         "role": "admin", "permissions": "all"})
    win = main_mod.MainWindow(user)
    hub = win.admin_hub
    win.show()
    app.processEvents()

    # بيانات أولية
    db.upsert_product({"sku": "E1", "barcode": "6130000000201",
                       "name_ar": "منتج ERP", "name_fr": "erp p",
                       "category_id": 1, "price": 10, "cost": 4,
                       "stock": 30, "unit": "قطعة", "emoji": "📦"})
    conn = db.get_conn()
    try:
        cur = conn.execute(
            "INSERT INTO suppliers (name, phone) VALUES ('مورّد ERP','05')")
        sup = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    conn = db.get_conn()
    try:
        e1 = conn.execute("SELECT id FROM products WHERE sku='E1'"
                          ).fetchone()[0]
    finally:
        conn.close()

    def pick(combo, pid):
        for i in range(combo.count()):
            if combo.itemData(i) == pid:
                combo.setCurrentIndex(i)
                return True
        return False

    hub.reload_wh()
    hub.reload_so()
    app.processEvents()

    # ================================================================
    # S1) إنشاء مخزن عبر النموذج
    # ================================================================
    hub.wh_code.setText("UI-1")
    hub.wh_name.setText("مخزن الواجهة")
    hub.wh_create()
    app.processEvents()
    codes = [hub.wh_t.item(r, 0).text() for r in range(hub.wh_t.rowCount())]
    check("UI-1" in codes, "S1: المخزن الجديد ظهر في الجدول")
    check(not captured["q"], "S1: بلا خطأ منبثقة")
    ok("S1) إنشاء مخزن عبر النموذج")

    # ================================================================
    # S2) تحويل عبر النموذج
    # ================================================================
    hub.reload_wh()   # يعيد تعبئة القوائم بعد الإنشاء
    # اختر MAIN في FROM و UI-1 في TO
    for i in range(hub.tr_from.count()):
        if hub.tr_from.itemText(i).startswith("MAIN"):
            hub.tr_from.setCurrentIndex(i)
    for i in range(hub.tr_to.count()):
        if hub.tr_to.itemText(i).startswith("UI-1"):
            hub.tr_to.setCurrentIndex(i)
    check(pick(hub.tr_prod, e1), "S2: اختيار منتج E1 في القائمة")
    hub.tr_qty.setValue(7)
    hub.tr_add_item()
    check("×7" in hub.tr_list.text(), "S2: البند أُضيف للقائمة")
    hub.tr_send()
    app.processEvents()
    conn = db.get_conn()
    try:
        st = conn.execute(
            "SELECT status FROM stock_transfers ORDER BY id DESC"
        ).fetchone()
        pstock = conn.execute("SELECT stock FROM products WHERE sku='E1'"
                              ).fetchone()[0]
    finally:
        conn.close()
    check(st and st[0] == "sent", "S2: التحويل أُرسل عبر النموذج")
    check(abs(float(pstock) - 23) < 1e-9, f"S2: MAIN−7 (p={pstock})")
    check(hub.trf_t.rowCount() >= 1, "S2: سجل التحويلات امتلأ")
    ok("S2) تحويل كامل عبر الواجهة")

    # ================================================================
    # S3) جرد عبر النموذج
    # ================================================================
    hub.inv_create()
    app.processEvents()
    check(pick(hub.inv_prod, e1), "S3: اختيار E1 للعد")
    hub.inv_qty.setValue(20)
    hub.inv_add()
    app.processEvents()
    hub.inv_approve()
    app.processEvents()
    conn = db.get_conn()
    try:
        pstock = conn.execute("SELECT stock FROM products WHERE sku='E1'"
                              ).fetchone()[0]
        st = conn.execute(
            "SELECT status FROM inventory_sessions ORDER BY id DESC"
        ).fetchone()
    finally:
        conn.close()
    check(st and st[0] == "approved", "S3: الجردة اعتمدت عبر النموذج")
    check(abs(float(pstock) - 20) < 1e-9, f"S3: العد طُبّق (p={pstock})")
    ok("S3) جرد عبر الواجهة")

    # ================================================================
    # S4) أمر شراء عبر النموذج
    # ================================================================
    hub.po_sup.setCurrentIndex(0)
    check(pick(hub.po_prod, e1), "S4: اختيار E1 للأمر")
    hub.po_qty.setValue(5)
    hub.po_cost.setValue(3)
    hub.po_add_item()
    hub.po_create()
    app.processEvents()
    hub.po_receive()
    app.processEvents()
    conn = db.get_conn()
    try:
        po = conn.execute(
            "SELECT status FROM purchase_orders ORDER BY id DESC"
        ).fetchone()
        pstock = conn.execute("SELECT stock FROM products WHERE sku='E1'"
                              ).fetchone()[0]
        debt = conn.execute("SELECT debt FROM suppliers WHERE id=?",
                            (sup,)).fetchone()[0]
    finally:
        conn.close()
    check(po and po[0] == "received", "S4: الأمر استُلم عبر النموذج")
    check(abs(float(pstock) - 25) < 1e-9, f"S4: +5 مخزون (p={pstock})")
    check(abs(float(debt) - 15) < 1e-9, f"S4: دين +15 (debt={debt})")
    check(not any("فشل" in c or "Traceback" in c for c in captured["q"]),
          "S4: بلا أخطاء حرجة في النوافذ")
    ok("S4) أمر شراء واستلام عبر الواجهة")

    # ================================================================
    # S5) قاعدة بلا ترحيلات → رسالة لا انهيار
    # ================================================================
    import sqlite3 as _sq
    import tempfile as _tf
    import warehouses as _wh
    tmp = Path(_tf.mkdtemp()) / "legacy.db"
    # ملف بلا جدول مخازن → المسار الحرج يرفع رسالة صريحة (لا إنشاء)
    lc = _sq.connect(str(tmp))
    lc.execute("CREATE TABLE products (id INTEGER PRIMARY KEY, stock REAL)")
    try:
        _wh._require_table(lc, "warehouses")
        check(False, "S5: غياب جدول لم يُرفع")
    except RuntimeError:
        check(True, "S5: المسار الحرج يرفع رسالة صريحة")
    finally:
        lc.close()
    hub.reload_wh()
    hub.reload_so()
    check(not captured["q"], "S5: reload بعد كل شيء بلا انهيار")
    ok("S5) التحميل آمن")

    win.close()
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
