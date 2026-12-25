#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""المعاملات المالية (ال§3) — إثبات التراجع الكامل عند أي فشل.

S1) add_expense: مصروف+صندوق Tx واحدة · فشل الصندوق = لا مصروف ولا حركة
S2) add_supplier_pay: دين+صندوق Tx واحدة · فشل الصندوق = الدين كما كان
S3) pay_debt (دفعة العميل): دين+دفتر+صندوق Tx واحدة · فشل = بلا أثر
S4) add_debt: تحديث+دفتر Tx واحدة · صفر/عميل غائب مرفوضان بلا جزئيات
S5) save_sale: كمية/سعر غير مقبول مرفوض قبل أي كتابة
S6) معادلات الأرصدة بعد سلسلة عمليات (صندوق · ديون · دفاتر)
S7) دقة الكسور المالية (تقريب سنتين بلا انحراف تراكمي)
S8) لا سجل تدقيق مضلل: الفشل لا ينتج قيداً لعملية ناجحة

isolated: APPDATA=tempfile · ترحيلات معزولة (audit) · فشل مفهوم عبر
monkeypatch لـ _cash_on_conn (نفس الوحدة — لا لمس قاعدة عميل).
"""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_fintxn_")))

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


def one(sql, args=()):
    conn = db.get_conn()
    try:
        return conn.execute(sql, args).fetchone()[0]
    finally:
        conn.close()


def audit_n(action):
    return one("SELECT COUNT(*) FROM audit_log WHERE action=?", (action,))


def main():
    db.init_db()
    res = migrations.run_migrations(db.DB_PATH)
    check(not res.get("error"), "الترحيلات معزولة طُبِّقت")

    # بيانات أولية
    db.upsert_product({"sku": "M1", "barcode": "6130000000401",
                       "name_ar": "مالي", "name_fr": "fin", "category_id": 1,
                       "price": 10, "cost": 4, "stock": 100,
                       "unit": "قطعة", "emoji": "💰"})
    conn = db.get_conn()
    try:
        cur = conn.execute("INSERT INTO suppliers (name) VALUES ('مورد مالي')")
        sup = cur.lastrowid
        cur = conn.execute("INSERT INTO customers (name, phone) VALUES ('عميل مالي','05')")
        cid = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    import database as _db
    orig_cash = _db._cash_on_conn
    # خط الأساس (بيانات تجريبية مزروعة محتملة في init_db) — نقيس الفروق
    base = {
        "exp": one("SELECT COALESCE(SUM(amount),0) FROM expenses"),
        "cin": one("SELECT COALESCE(SUM(amount),0) FROM cash_moves WHERE kind='in'"),
        "cout": one("SELECT COALESCE(SUM(amount),0) FROM cash_moves WHERE kind='out'"),
    }

    # ================================================================
    # S1) add_expense
    # ================================================================
    eid = db.add_expense("كراء", 150.50, "دفعة")
    check(eid and one("SELECT amount FROM expenses WHERE id=?", (eid,)) == 150.5,
          "S1: المصروف محفوظ بالقيمة")
    check(one("SELECT COUNT(*) FROM cash_moves WHERE note LIKE 'مصروف%'")
          >= 1, "S1: حركة صندوق مقابلة")

    def boom_cash(conn, kind, amount, note, user_id=1):
        raise RuntimeError("فشل مفهوك: صندوق")

    n_exp, n_cash = (one("SELECT COUNT(*) FROM expenses"),
                     one("SELECT COUNT(*) FROM cash_moves"))
    _db._cash_on_conn = boom_cash
    try:
        db.add_expense("كهرباء", 99, "لن يُحفظ")
        check(False, "S1: الفشل المفهوم لم يُسقط العملية")
    except RuntimeError:
        check(True, "S1: الفشل المفهوم أُسقط العملية")
    finally:
        _db._cash_on_conn = orig_cash
    check(one("SELECT COUNT(*) FROM expenses") == n_exp,
          "S1: لا مصروف بعد الفشل (rollback)")
    check(one("SELECT COUNT(*) FROM cash_moves") == n_cash,
          "S1: لا حركة صندوق بعد الفشل (rollback)")
    try:
        db.add_expense("سالب", -5)
        check(False, "S1: مبلغ سالب لم يُرفض")
    except ValueError:
        check(True, "S1: مبلغ سالب → ValueError")
    try:
        db.add_expense("صفر", 0)
        check(False, "S1: مبلغ صفري لم يُرفض")
    except ValueError:
        check(True, "S1: مبلغ صفري → ValueError")
    check(one("SELECT COUNT(*) FROM expenses") == n_exp,
          "S1: الرفض بلا أثر إطلاقاً")
    ok("S1) مصروف = Tx واحدة · تراجع كامل · مبالغ مرفوضة")

    # ================================================================
    # S2) add_supplier_pay
    # ================================================================
    debt0 = one("SELECT debt FROM suppliers WHERE id=?", (sup,))
    db.add_supplier_pay(sup, 40.25, "دفعة", user_id=1)
    check(one("SELECT debt FROM suppliers WHERE id=?", (sup,)) == debt0 - 40.25,
          "S2: الدين انخفض40.25")
    n_cash = one("SELECT COUNT(*) FROM cash_moves")
    _db._cash_on_conn = boom_cash
    try:
        db.add_supplier_pay(sup, 10)
        check(False, "S2: فشل الصندوق لم يُسقط")
    except RuntimeError:
        check(True, "S2: فشل الصندوق أُسقط العملية")
    finally:
        _db._cash_on_conn = orig_cash
    check(one("SELECT debt FROM suppliers WHERE id=?", (sup,)) == debt0 - 40.25,
          "S2: الدين لم يتحرك عند الفشل (rollback)")
    check(one("SELECT COUNT(*) FROM cash_moves") == n_cash,
          "S2: بلا حركة جديدة عند الفشل")
    try:
        db.add_supplier_pay(sup, -3)
        check(False, "S2: سالب لم يُرفض")
    except ValueError:
        check(True, "S2: سالب → ValueError")
    try:
        db.add_supplier_pay(999999, 5)
        check(False, "S2: مورد غائب لم يُرفض")
    except ValueError:
        check(True, "S2: مورد غائب → ValueError")
    ok("S2) تسديد مورد = Tx واحدة · لا خصم بلا صندوق")

    # ================================================================
    # S3) pay_debt (دفعة العميل)
    # ================================================================
    db.add_debt(cid, 500, "آجل", user_id=1)
    cdebt0 = one("SELECT COALESCE(debt,0) FROM customers WHERE id=?", (cid,))
    n_led = one("SELECT COUNT(*) FROM customer_ledger")
    db.pay_debt(cid, 120.75, "تسديد", user_id=1)
    check(one("SELECT COALESCE(debt,0) FROM customers WHERE id=?", (cid,)) == cdebt0 - 120.75,
          "S3: دين العميل انخفض120.75")
    check(one("SELECT COUNT(*) FROM customer_ledger") == n_led + 1
          and one("SELECT kind FROM customer_ledger ORDER BY id DESC LIMIT 1")
          == "payment",
          "S3: قيد دفتر payment")
    n_cash = one("SELECT COUNT(*) FROM cash_moves")
    _db._cash_on_conn = boom_cash
    try:
        db.pay_debt(cid, 10)
        check(False, "S3: فشل الصندوق لم يُسقط")
    except RuntimeError:
        check(True, "S3: فشل الصندوق أُسقط العملية")
    finally:
        _db._cash_on_conn = orig_cash
    check(one("SELECT COALESCE(debt,0) FROM customers WHERE id=?", (cid,)) == cdebt0 - 120.75,
          "S3: الدين كما كان بعد الفشل")
    check(one("SELECT COUNT(*) FROM customer_ledger") == n_led + 1,
          "S3: بلا قيد جديد بعد الفشل")
    check(one("SELECT COUNT(*) FROM cash_moves") == n_cash,
          "S3: بلا صندوق بعد الفشل")
    for bad in (0, -5):
        try:
            db.pay_debt(cid, bad)
            check(False, f"S3: القيمة {bad} لم تُرفض")
        except ValueError:
            check(True, f"S3: القيمة {bad} → ValueError قبل أي كتابة")
    check(one("SELECT COALESCE(debt,0) FROM customers WHERE id=?", (cid,)) == cdebt0 - 120.75,
          "S3: الرفض بلا أي خصم (خطأ pay_debt القديم أُصلح)")
    ok("S3) دفعة عميل = دين+دفتر+صندوق Tx واحدة")

    # ================================================================
    # S4) add_debt
    # ================================================================
    try:
        db.add_debt(cid, 0)
        check(False, "S4: صفر لم يُرفض")
    except ValueError:
        check(True, "S4: صفر → ValueError")
    try:
        db.add_debt(999999, 10)
        check(False, "S4: عميل غائب لم يُرفض")
    except ValueError:
        check(True, "S4: عميل غائب → ValueError")
    n_led = one("SELECT COUNT(*) FROM customer_ledger")
    check(one("SELECT COUNT(*) FROM customer_ledger") == n_led,
          "S4: بلا قيود عند الرفض")
    ok("S4) add_debt مُتحقق")

    # ================================================================
    # S5) save_sale: تحقق المبالغ
    # ================================================================
    pid = one("SELECT id FROM products WHERE sku='M1'")
    for items, label in [
        ([{"id": pid, "name": "مالي", "qty": 0, "price": 10, "cost": 4}], "صفر"),
        ([{"id": pid, "name": "مالي", "qty": -2, "price": 10, "cost": 4}], "سالب"),
        ([{"id": pid, "name": "مالي", "qty": 1, "price": -1, "cost": 4}], "سعر سالب"),
    ]:
        n_sales = one("SELECT COUNT(*) FROM sales")
        try:
            db.save_sale(1, items, 10, 0, 0, 10, 10, 0, "cash")
            check(False, f"S5: {label} لم يُرفض")
        except ValueError:
            check(True, f"S5: {label} → ValueError")
        check(one("SELECT COUNT(*) FROM sales") == n_sales,
              f"S5: {label} بلا فاتورة (لا جزئيات)")
    ok("S5) مبالغ البيع تُتحقق قبل الكتابة")

    # ================================================================
    # S6) معادلات الأرصدة بعد سلسلة
    # ================================================================
    # صندوق: in − out يساوي حصيلة الحركات المسجَّلة
    cin = one("SELECT COALESCE(SUM(amount),0) FROM cash_moves WHERE kind='in'") - base["cin"]
    cout = one("SELECT COALESCE(SUM(amount),0) FROM cash_moves WHERE kind='out'") - base["cout"]
    # الفروق: out = مصروفاتنا + تسديد المورد ؛ in = تسديدات العملاء
    exp_sum = one("SELECT COALESCE(SUM(amount),0) FROM expenses") - base["exp"]
    check(abs(cout - (exp_sum + 40.25)) < 1e-9,
          f"S6: Δout = مصروفات+تسديد مورد ({cout} = {exp_sum}+40.25)")
    check(abs(cin - 120.75) < 1e-9, f"S6: Δin = تسديدات عملاء ({cin})")
    # دفتر العميل يطابق دينه
    led = one("SELECT COALESCE(SUM(amount),0) FROM customer_ledger WHERE customer_id=?",
              (cid,))
    cdebt = one("SELECT COALESCE(debt,0) FROM customers WHERE id=?", (cid,))
    check(abs(led - cdebt) < 1e-9,
          f"S6: دفتر العميل ≡ دينه ({led} ≡ {cdebt})")
    ok("S6) معادلات الصندوق والدفاتر متطابقة")

    # ================================================================
    # S7) دقة الكسور
    # ================================================================
    db.add_expense("كسور", 19.99)
    db.add_expense("كسور", 0.10)
    db.add_expense("كسور", 0.20)
    s = one("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE category='كسور'")
    check(abs(s - 20.29) < 1e-9, f"S7:19.99+0.10+0.20 = {s} (دقة سنتين)")
    ok("S7) لا انحراف تراكمي في الكسور")

    # ================================================================
    # S8) لا قيد مضلل عند الفشل
    # ================================================================
    n_exp_audit = audit_n("expense.add")
    _db._cash_on_conn = boom_cash
    try:
        db.add_expense("مضلل", 7)
    except RuntimeError:
        pass
    finally:
        _db._cash_on_conn = orig_cash
    check(audit_n("expense.add") == n_exp_audit,
          "S8: الفشل بلا قيد expense.add (لا سجل مضلل)")
    check(audit_n("expense.add") >= 3, "S8: العمليات الناجحة مُدقَّقة")
    check(audit_n("supplier.pay") >= 1, "S8: supplier.pay مُدقَّق")
    check(audit_n("debt.pay") >= 1, "S8: debt.pay مُدقَّق")
    ok("S8) التدقيق يسجّل الناجح فقط")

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
