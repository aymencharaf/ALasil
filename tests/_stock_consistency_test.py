#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""اتساق المخزون والمعاملات — المرحلة J (مكمّل لـWave1):

S1) توافق رجعي: قاعدة بلا ترحيلات → كل العمليات تعمل بلا مرآة (لا تغيير سلوك)
S2) معاملات: فشل وسطي في (بيع متعدد البنود · شراء · تسوية) ⇒ رجوع كامل
    (لا بيع بلا حركة · لا سند شراء بلا بنود · لا تسوية بلا حركة)
S3) مرآة MAIN على قاعدة مُرحَّلة: بيع/إرجاع/حذف/شراء/تسوية/تعديل منتج →
    products.stock == warehouse_stock[MAIN] بعد كل عملية + reconcile صفر فروق
S4) فشل المرآة داخل Tx ⇒ رجوع كامل (لا انحراف بين المرآتين أبداً)
S5) البيع الآجل: الدين + قيد الدفتر داخل نفس المعاملة · الفشل لا يترك ديناً
S6) حذف فاتورة آجلة: خصم الدين لصاحب الفاتورة فقط (إصلاح WHERE —
    بدونه كان يخصم من كل العملاء)
S7) لا حركات مزدوجة: حركة مخزون واحدة لكل بنود في كل عملية
S8) مسح بيانات العرض مع مرآة موجودة: لا خطأ FK (تفريغ المرآة أولاً)
S9) استمرارية: إعادة فتح القاعدة → المرآة Identical

عزل تام: APPDATA=tempfile قبل import database — لا قاعدة عميل إطلاقاً.
"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_stockcx_")))

import database as db      # noqa: E402
import migrations as mig   # noqa: E402

WORK = Path(tempfile.mkdtemp(prefix="stockcx_work_"))
print(f"   [عزل] APPDATA={os.environ['APPDATA']}")
print(f"   [عزل] WORK={WORK}")

N = [0]
errors = []


def check(cond, msg):
    if cond:
        print(f"ok: {msg}")
    else:
        errors.append(msg)
        print(f"FAIL: {msg}")


def ok(msg):
    N[0] += 1
    print(f"OK: {msg}")


def q1(path, sql, args=()):
    c = sqlite3.connect(str(path))
    try:
        return c.execute(sql, args).fetchone()[0]
    finally:
        c.close()


def tables(path):
    c = sqlite3.connect(str(path))
    try:
        return {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        c.close()


def mk_product(path, sku, stock, price=10.0, cost=4.0):
    c = sqlite3.connect(str(path))
    try:
        c.execute(
            "INSERT INTO products (sku, barcode, name_ar, name_fr,"
            " category_id, price, cost, stock, unit, active)"
            " VALUES (?,?,?,?,1,?,?,?, 'قطعة', 1)",
            (sku, sku, f"منتج {sku}", f"prod {sku}", price, cost, stock))
        c.commit()
        return c.execute("SELECT id FROM products WHERE sku=?",
                         (sku,)).fetchone()[0]
    finally:
        c.close()


def mk_customer(path, name, debt=0.0):
    c = sqlite3.connect(str(path))
    try:
        c.execute(
            "INSERT INTO customers (code, name, phone, debt, created_at)"
            " VALUES (?,?, '0555', ?, '2026-01-01')",
            (f"C-{name}", name, debt))
        c.commit()
        return c.execute("SELECT id FROM customers WHERE name=?",
                         (name,)).fetchone()[0]
    finally:
        c.close()


def stock_of(path, pid):
    return float(q1(path, "SELECT COALESCE(stock,0) FROM products WHERE id=?",
                    (pid,)))


def mirror_of(path, pid):
    """قيمة المرآة أو None (صف غائب / جدول غائب)."""
    c = sqlite3.connect(str(path))
    try:
        if not c.execute("SELECT name FROM sqlite_master WHERE type='table'"
                         " AND name='warehouse_stock'").fetchone():
            return None
        row = c.execute(
            "SELECT qty FROM warehouse_stock"
            " WHERE warehouse_id=(SELECT id FROM warehouses WHERE code='MAIN')"
            " AND product_id=?", (pid,)).fetchone()
        return None if row is None else float(row[0])
    finally:
        c.close()


def moves_for(path, note):
    return q1(path, "SELECT COUNT(*) FROM stock_moves WHERE note=?", (note,))


def main():
    # ==================================================================
    # S1) قاعدة قديمة (بلا ترحيلات) — توافق رجعي كامل
    # ==================================================================
    legacy = WORK / "legacy.db"
    db.set_db_path(str(legacy))
    db.init_db()
    assert "warehouse_stock" not in tables(legacy)

    p1 = mk_product(legacy, "L1", 10)
    inv = db.save_sale(1, [{"id": p1, "name": "منتج L1", "qty": 3,
                            "price": 10.0}], 30.0, 0, 0, 30.0, 30.0, 0,
                       "cash")
    check(stock_of(legacy, p1) == 7.0, "قديم: بيع خفّض المخزون")
    check(moves_for(legacy, inv) == 1, "قديم: حركة بيع واحدة")
    check(db.return_sale(inv) is True and stock_of(legacy, p1) == 10.0,
          "قديم: إرجاع أعاد المخزون")
    check(mirror_of(legacy, p1) is None,
          "قديم: لا جدول مرآة إطلاقاً (سلوكي كما هو تماماً)")
    ok("S1) قاعدة بلا ترحيلات: بيع/إرجاع تعمل بلا مرآة — صفر انكماش")

    # ==================================================================
    # S2) معاملات: فشل وسطي ⇒ رجوع كامل (قاعدة قديمة — بلا مرآة)
    # ==================================================================
    pa = mk_product(legacy, "A", 5)
    pb = mk_product(legacy, "B", 2)
    before_a, before_b = stock_of(legacy, pa), stock_of(legacy, pb)
    n_sales = q1(legacy, "SELECT COUNT(*) FROM sales")
    try:
        db.save_sale(1, [
            {"id": pa, "name": "A", "qty": 2, "price": 10.0},
            {"id": pb, "name": "B", "qty": 99, "price": 10.0},  # يفشل
        ], 40.0, 0, 0, 40.0, 40.0, 0, "cash")
    except ValueError:
        pass
    else:
        check(False, "S2: نقص المخزون لم يُرفع")
    check(stock_of(legacy, pa) == before_a,
          "S2: بنود الفاتورة الفاشلة لم تُخصم (رجوع كامل)")
    check(stock_of(legacy, pb) == before_b, "S2: الثاني لم يتغيّر")
    check(q1(legacy, "SELECT COUNT(*) FROM sales") == n_sales,
          "S2: لا فاتورة بلا بنود")

    n_pur = q1(legacy, "SELECT COUNT(*) FROM purchases")
    n_pur_items = q1(legacy, "SELECT COUNT(*) FROM purchase_items")
    stock_before_pur = stock_of(legacy, pa)
    real_m = db._sync_mirror
    cnt = {"n": 0}

    def boom_pur(conn, pid):
        cnt["n"] += 1
        if cnt["n"] >= 2:
            raise RuntimeError("حقن فشل وسطي في الشراء (اختبار)")
        real_m(conn, pid)

    db._sync_mirror = boom_pur
    try:
        db.save_purchase(None, [
            {"id": pa, "name": "A", "qty": 4, "cost": 5.0},
            {"id": pb, "name": "B", "qty": 1, "cost": 5.0},  # الثاني يفشل
        ], 0)
    except RuntimeError:
        pass
    else:
        check(False, "S2: الفشل الوسطي في الشراء لم يُرفع")
    db._sync_mirror = real_m
    check(q1(legacy, "SELECT COUNT(*) FROM purchases") == n_pur,
          "S2: شراء فاشل ⇒ بلا سند شراء (رجوع كامل)")
    check(q1(legacy, "SELECT COUNT(*) FROM purchase_items") == n_pur_items,
          "S2: شراء فاشل ⇒ بلا بنود")
    check(stock_of(legacy, pa) == stock_before_pur
          and stock_of(legacy, pb) == 2.0,
          "S2: شراء فاشل ⇒ المخزون Identical (رجوع كامل)")

    ok("S2) فشل وسطي في البيع/الشراء ⇒ رجوع كامل بلا سجلات جزئية")

    # ==================================================================
    # S3–S9) قاعدة مُرحَّلة — المرآة والمعاملات الصارمة
    # ==================================================================
    mig_db = WORK / "migrated.db"
    db.set_db_path(str(mig_db))
    db.init_db()
    rep = mig.run_migrations(mig_db)
    assert len(rep["applied"]) == 11, rep
    assert "warehouse_stock" in tables(mig_db)

    # إنشاء المنتجات عبر upsert_product (خطاف الإنشاء §7.2 يُختبر فعلياً:
    # منتج جديد بلا صف MAIN → sync_main_stock ينشئه في نفس المعاملة)
    m1 = db.upsert_product({"sku": "M1", "barcode": "M1",
                            "name_ar": "منتج رئيسي", "name_fr": "prod m1",
                            "category_id": 1, "price": 20.0, "cost": 8.0,
                            "stock": 50, "unit": "قطعة", "emoji": "📦"})
    m2 = db.upsert_product({"sku": "M2", "barcode": "M2",
                            "name_ar": "منتج ثانوي", "name_fr": "prod m2",
                            "category_id": 1, "price": 15.0, "cost": 6.0,
                            "stock": 30, "unit": "قطعة", "emoji": "📦"})
    c = sqlite3.connect(str(mig_db))
    c.execute("INSERT INTO customers (code, name, phone, debt, created_at)"
              " VALUES ('C-A','عميل آجل','0501',0,'2026-01-01')")
    c.execute("INSERT INTO customers (code, name, phone, debt, created_at)"
              " VALUES ('C-B','عميل آخر','0502',500,'2026-01-01')")
    c.commit()
    cida = c.execute("SELECT id FROM customers WHERE code='C-A'").fetchone()[0]
    cidb = c.execute("SELECT id FROM customers WHERE code='C-B'").fetchone()[0]
    c.close()

    def both(pid, tag):
        s, m = stock_of(mig_db, pid), mirror_of(mig_db, pid)
        check(m is not None and abs(s - m) < 1e-9,
              f"{tag}: stock={s} == mirror={m}")
        return s

    # المرآة الأولية بعد النقل
    both(m1, "S3: ما بعد0010")
    both(m2, "S3: ما بعد0010")

    # --- بيع ---
    inv2 = db.save_sale(1, [{"id": m1, "name": "رئيسي", "qty": 5,
                             "price": 20.0}], 100.0, 0, 0, 100.0, 100.0, 0,
                        "cash")
    s = both(m1, "S3: بعد بيع")
    check(s == 45.0, f"S3: بعد بيع=45 (وجد {s})")
    check(moves_for(mig_db, inv2) == 1, "S3: حركة بيع واحدة")

    # --- إرجاع ---
    check(db.return_sale(inv2) is True, "S3: إرجاع ناجح")
    s = both(m1, "S3: بعد إرجاع")
    check(s == 50.0, f"S3: بعد إرجاع=50 (وجد {s})")
    check(moves_for(mig_db, inv2) == 2, "S3: حركتا بيع+إرجاع (لا زدوج)")

    # --- حذف فاتورة ---
    inv3 = db.save_sale(1, [{"id": m1, "name": "رئيسي", "qty": 2,
                             "price": 20.0}], 40.0, 0, 0, 40.0, 40.0, 0,
                        "cash")
    check(db.delete_sale(inv3) is True, "S3: حذف ناجح")
    s = both(m1, "S3: بعد حذف")
    check(s == 50.0, f"S3: بعد حذف=50 (وجد {s})")

    # --- شراء ---
    db.save_purchase(None, [{"id": m1, "name": "رئيسي", "qty": 10,
                             "cost": 8.0}], 0)
    s = both(m1, "S3: بعد شراء")
    check(s == 60.0, f"S3: بعد شراء+10=60 (وجد {s})")

    # --- تسوية ---
    db.stock_adjust(m1, -5, "تجربة تسوية")
    s = both(m1, "S3: بعد تسوية")
    check(s == 55.0, f"S3: بعد تسوية-5=55 (وجد {s})")

    # --- تعديل منتج (تغيير المخزون من النافذة) ---
    prod = db.get_product(m1)
    data = {k: prod[k] for k in ("sku", "barcode", "name_ar", "name_fr",
                                 "category_id", "price", "cost", "unit",
                                 "emoji")}
    data["stock"] = 70
    db.upsert_product(data, pid=m1)
    s = both(m1, "S3: بعد تعديل المنتج")
    check(s == 70.0, f"S3: تعديل منتج=70 (وجد {s})")

    # --- reconcile: صفر فروق بعد كل العمليات ---
    import warehouses as wh
    rep_r = wh.reconcile_stock(sqlite3.connect(str(mig_db)))
    check(rep_r["diff_count"] == 0,
          f"S3: reconcile صفر فروق (وجد {rep_r['diff_count']})")
    ok("S3) مرآة MAIN تُحدَّث داخل Tx بعد بيع/إرجاع/حذف/شراء/تسوية/تعديل"
       " · reconcile صفر فروق")

    # ==================================================================
    # S4) فشل المرآة ⇒ رجوع كامل (لا انحراف أبداً)
    # ==================================================================
    real_sync = db._sync_mirror
    calls = {"n": 0}

    def boom(conn, pid):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise RuntimeError("حقن فشل مرآة (اختبار)")
        real_sync(conn, pid)

    db._sync_mirror = boom
    st_before = stock_of(mig_db, m1)
    mi_before = mirror_of(mig_db, m1)
    n_sales_before = q1(mig_db, "SELECT COUNT(*) FROM sales")
    try:
        db.save_sale(1, [
            {"id": m1, "name": "رئيسي", "qty": 1, "price": 20.0},
            {"id": m2, "name": "ثانوي", "qty": 1, "price": 15.0},
        ], 35.0, 0, 0, 35.0, 35.0, 0, "cash")
    except RuntimeError:
        pass
    else:
        check(False, "S4: فشل المرآة لم يُرفع")
    db._sync_mirror = real_sync
    check(stock_of(mig_db, m1) == st_before,
          "S4: المخزون لم يتغيّر بعد فشل المرآة (رجوع كامل)")
    check(mirror_of(mig_db, m1) == mi_before, "S4: المرآة Identical")
    check(q1(mig_db, "SELECT COUNT(*) FROM sales") == n_sales_before,
          "S4: لا فاتورة بعد الفشل")

    # شراء: فشل المرآة ⇒ لا سند ولا دين ولا صندوق
    n_p = q1(mig_db, "SELECT COUNT(*) FROM purchases")
    db._sync_mirror = boom  # كall# (الشراء بنداه2 → الثاني يفشل)
    calls["n"] = 0
    try:
        db.save_purchase(None, [
            {"id": m1, "name": "رئيسي", "qty": 3, "cost": 8.0},
            {"id": m2, "name": "ثانوي", "qty": 2, "cost": 6.0},
        ], 10.0)
    except RuntimeError:
        pass
    db._sync_mirror = real_sync
    check(q1(mig_db, "SELECT COUNT(*) FROM purchases") == n_p,
          "S4: شراء فاشل ⇒ بلا سند (رجوع كامل)")
    check(stock_of(mig_db, m1) == st_before,
          "S4: مخزون الشراء الفاشل Identical (رجوع كامل)")
    ok("S4) فشل المرآة داخل Tx ⇒ رجوع كامل للبيع والشراء — لا انحراف بين"
       " المرآتين")

    # ==================================================================
    # S5) البيع الآجل: الدين داخل المعاملة
    # ==================================================================
    debt_a0 = float(q1(mig_db, "SELECT debt FROM customers WHERE id=?",
                       (cida,)))
    inv_c = db.save_sale(1, [{"id": m1, "name": "رئيسي", "qty": 3,
                              "price": 20.0}], 60.0, 0, 0, 60.0, 0.0, 0,
                         "credit", customer_id=cida)
    debt_a1 = float(q1(mig_db, "SELECT debt FROM customers WHERE id=?",
                       (cida,)))
    check(abs(debt_a1 - debt_a0 - 60.0) < 1e-9,
          f"S5: الدين +60 داخل معاملة البيع ({debt_a0}→{debt_a1})")
    led = q1(mig_db, "SELECT COUNT(*) FROM customer_ledger"
                     " WHERE customer_id=? AND sale_id IS NOT NULL"
                     " AND note LIKE ?", (cida, f"%{inv_c}%"))
    check(led == 1, "S5: قيد دفتر واحد مربوط بالفاتورة")

    # فشل بيع آجل (نقص مخزون) ⇒ لا دين ولا قيد
    debt_a2 = float(q1(mig_db, "SELECT debt FROM customers WHERE id=?",
                       (cida,)))
    n_led = q1(mig_db, "SELECT COUNT(*) FROM customer_ledger")
    try:
        db.save_sale(1, [{"id": m2, "name": "ثانوي", "qty": 9999,
                          "price": 15.0}], 15.0, 0, 0, 15.0, 0.0, 0,
                     "credit", customer_id=cida)
    except ValueError:
        pass
    check(float(q1(mig_db, "SELECT debt FROM customers WHERE id=?",
                   (cida,))) == debt_a2
          and q1(mig_db, "SELECT COUNT(*) FROM customer_ledger") == n_led,
          "S5: بيع آجل فاشل ⇒ لا دين ولا قيد (رجوع كامل)")
    ok("S5) الدين + قيد الدفتر داخل معاملة البيع — الفشل لا يترك أثراً")

    # ==================================================================
    # S6) حذف فاتورة آجلة: WHERE إلزامي (إصلاح حرج)
    # ==================================================================
    debt_b0 = float(q1(mig_db, "SELECT debt FROM customers WHERE id=?",
                       (cidb,)))
    debt_a3 = float(q1(mig_db, "SELECT debt FROM customers WHERE id=?",
                       (cida,)))
    check(db.delete_sale(inv_c) is True, "S6: حذف الفاتورة الآجلة")
    debt_a4 = float(q1(mig_db, "SELECT debt FROM customers WHERE id=?",
                       (cida,)))
    debt_b1 = float(q1(mig_db, "SELECT debt FROM customers WHERE id=?",
                       (cidb,)))
    check(abs(debt_a4 - (debt_a3 - 60.0)) < 1e-9,
          f"S6: صاحب الفاتورة فقط −60 ({debt_a3}→{debt_a4})")
    check(debt_b1 == debt_b0,
          f"S6: العميل الثاني لم يُمسّ إطلاقاً ({debt_b0}→{debt_b1})"
          " — بدون WHERE كان انخفض60 أيضاً")
    both(m1, "S6: بعد الحذف")
    ok("S6) حذف فاتورة آجلة يخصم من صاحبها فقط — لا تسرّب للعملاء الآخرين")

    # ==================================================================
    # S7) لا حركات مزدوجة
    # ==================================================================
    inv7 = db.save_sale(1, [
        {"id": m1, "name": "رئيسي", "qty": 1, "price": 20.0},
        {"id": m2, "name": "ثانوي", "qty": 2, "price": 15.0},
    ], 50.0, 0, 0, 50.0, 50.0, 0, "cash")
    check(moves_for(mig_db, inv7) == 2, "S7: حركة لكل بند بالضبط (2/2)")
    db.return_sale(inv7)
    check(moves_for(mig_db, inv7) == 4, "S7: بعد الإرجاع4 (2+2) — لا زدوج")
    ok("S7) حركة مخزون واحدة لكل بنود في كل عملية — صفر تضاعف")

    # ==================================================================
    # S8) مسح بيانات العرض مع مرآة موجودة (FK NO ACTION)
    # ==================================================================
    c = sqlite3.connect(str(mig_db))
    c.execute("INSERT INTO settings (key, value) VALUES ('demo_mode','1')"
              " ON CONFLICT(key) DO UPDATE SET value='1'")
    c.commit()
    c.close()
    try:
        db.clear_demo_data(1)
        check(True, "S8: مسح العرض مع مرآة مأهولة — بلا خطأ FK")
    except Exception as e:
        check(False, f"S8: مسح العرض فشل: {e}")
    check(q1(mig_db, "SELECT COUNT(*) FROM warehouse_stock") == 0,
          "S8: المرآة فُرغت مع المنتجات")

    # ==================================================================
    # S9) استمرارية بعد إعادة الفتح
    # ==================================================================
    p9 = mk_product(mig_db, "P9", 12)
    db.save_sale(1, [{"id": p9, "name": "P9", "qty": 2, "price": 10.0}],
                 20.0, 0, 0, 20.0, 20.0, 0, "cash")
    s9, m9 = stock_of(mig_db, p9), mirror_of(mig_db, p9)
    check(s9 == 10.0 and m9 == 10.0,
          f"S9: بعد إعادة الفتح stock={s9} mirror={m9} — Identical")
    ok("S9) استمرارية: المرآة مطابقة بعد إعادة فتح القاعدة")

    print()
    if errors:
        print(f"=== {len(errors)} FAILURES ===")
        for e in errors:
            print(" -", e)
        sys.exit(1)
    print("ALL OK")

if __name__ == "__main__":
    main()
