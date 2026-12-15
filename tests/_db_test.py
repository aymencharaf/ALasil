#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Functional DB acceptance — operations, not just UI presence:
   - schema (all core tables), integrity, WAL/FK pragmas
   - settings / categories / products CRUD + barcode + soft-delete
   - sale lifecycle: session -> sale (stock-, invoice, cash) -> return (stock+)
   - stock guard (insufficient qty raises), holds, low stock, stock moves
   - customers + debts + ledger, suppliers + purchases (stock+, supplier debt)
   - expenses (cash-), cash sessions/moves, units, auth (bcrypt)
   - persistence across reopen, backup -> restore roundtrip
   - paths: DB lives in isolated APPDATA, never in the install dir
   Runs ONLY on a temp database — the real data file is never touched.
"""
import os
import sqlite3
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="alasil_dbtest_"))
os.environ["APPDATA"] = str(_TMP)  # isolate receipts/cards/etc too

errors = []


def check(cond, msg):
    if cond:
        print("ok:", msg)
    else:
        errors.append(msg)
        print("FAIL:", msg)


def expect_raise(fn, msg):
    try:
        fn()
    except Exception:
        check(True, msg)
        return
    check(False, msg + " (no exception raised)")


legacy_existed = (ROOT / "alasil.db").exists()

try:
    import database as db

    db.set_db_path(_TMP / "test.db")  # custom path: no migration side effects

    # ============================================================ A. init/schema
    db.init_db()
    check(db.DB_PATH == _TMP / "test.db", f"db: temp path used ({db.DB_PATH})")
    ok, msg = db.integrity_ok()
    check(ok, f"integrity_check on fresh db ({msg})")

    gc = db.get_conn()  # pragma foreign_keys is PER-connection — use app conn
    fk = gc.execute("PRAGMA foreign_keys").fetchone()[0]
    jm = gc.execute("PRAGMA journal_mode").fetchone()[0]
    bt = gc.execute("PRAGMA busy_timeout").fetchone()[0]
    tabs = {r[0] for r in gc.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    gc.close()
    check(fk == 1, "pragma: foreign_keys ON")
    check(jm == "wal", f"pragma: WAL mode ({jm})")
    check(bt >= 1000, f"pragma: busy_timeout ({bt})")
    need = {"users", "categories", "products", "sales", "sale_items", "settings",
            "holds", "customers", "customer_ledger", "suppliers", "purchases",
            "purchase_items", "expenses", "cash_sessions", "cash_moves",
            "stock_moves", "login_attempts", "units"}
    missing = need - tabs
    check(not missing, f"schema: core tables present ({sorted(missing) or 'all'})")

    # ============================================================ B. settings
    db.set_setting("audit_key", "قيمة123")
    check(db.get_setting("audit_key") == "قيمة123", "settings: set/get roundtrip")
    check(db.get_setting("no_such_key", "افتراضي") == "افتراضي",
          "settings: default when missing")

    # ============================================================ C. categories
    cid = db.upsert_category("مواد غذائية", "Alimentaire", "#123456")
    cats = db.fetch_categories()
    check(any(c["name_ar"] == "مواد غذائية" for c in cats),
          "categories: created + fetched")

    # ============================================================ D. products
    prod = {"sku": "SKU-001", "barcode": "6130000000011",
            "name_ar": "أرز5كغ", "name_fr": "Riz 5kg",
            "category_id": cid, "price": 500.0, "cost": 400.0,
            "stock": 10.0, "unit": "كيس", "emoji": "\U0001f35a",
            "price_locked": 0}
    db.upsert_product(prod)
    p = db.find_by_barcode("6130000000011")
    check(p is not None and p["name_ar"] == "أرز5كغ",
          "products: insert + barcode lookup")
    pid = p["id"]
    db.upsert_product({**prod, "price": 550.0, "unlock_prices": True}, pid=pid)
    p2 = db.get_product(pid)
    check(float(p2["price"]) == 550.0, "products: update price")
    found = db.fetch_products(category_id=cid, query="أرز")
    check(any(x["id"] == pid for x in found), "products: name search")
    db.delete_product(pid)
    check(db.find_by_barcode("6130000000011") is None,
          "products: soft-delete hides from barcode")

    # product for sale flow (separate, stays active)
    prod2 = {**prod, "sku": "SKU-002", "barcode": "6130000000028",
             "name_ar": "سكر1كغ", "name_fr": "Sucre 1kg", "stock": 8.0}
    db.upsert_product(prod2)
    p2id = db.find_by_barcode("6130000000028")["id"]

    # ============================================================ E. sale flow
    sid = db.open_session(1, 2000.0)
    check(bool(sid), "cash: session opened")
    check(db.current_session() is not None, "cash: current session visible")

    items = [{"id": p2id, "name": "سكر1كغ", "qty": 3, "price": 550.0}]
    invoice = db.save_sale(1, items, subtotal=1650.0, discount=0.0, tax=0.0,
                           total=1650.0, paid=1650.0, change=0.0, method="cash")
    check(invoice.startswith("INV-"), f"sale: invoice issued ({invoice})")
    st = db.get_product(p2id)
    check(float(st["stock"]) == 5.0, f"sale: stock decremented 8->5 ({st['stock']})")
    n, s = db.sales_today()
    check(n >= 1 and s >= 1650.0, f"sale: counted in today ({n}, {s})")
    row, sale_items = db.get_sale_by_invoice(invoice)  # returns (sale, items)
    check(row is not None and float(row["total"]) == 1650.0
          and len(sale_items) == 1 and float(sale_items[0]["qty"]) == 3,
          "sale: retrievable by invoice with its items")
    moves = db.list_stock_moves()
    check(any(m["note"] == invoice for m in moves),
          "sale: stock move recorded")

    expect_raise(
        lambda: db.save_sale(1, [{"id": p2id, "name": "سكر1كغ", "qty": 999,
                                  "price": 550.0}],
                             subtotal=0, discount=0, tax=0, total=0,
                             paid=0, change=0, method="cash"),
        "sale: insufficient stock rejected (transaction rolled back)")
    st_after_fail = db.get_product(p2id)
    check(float(st_after_fail["stock"]) == 5.0,
          "sale: failed sale did not change stock (rollback)")

    check(db.return_sale(invoice) is True, "return: sale returned")
    st3 = db.get_product(p2id)
    check(float(st3["stock"]) == 8.0, f"return: stock restored ({st3['stock']})")
    check(db.return_sale(invoice) is False, "return: double-return refused")

    # ============================================================ F. holds
    db.save_hold(1, items, 0.0)
    holds = db.list_holds()
    check(len(holds) >= 1, "holds: saved + listed")
    popped = db.pop_hold(holds[0]["id"])
    check(popped is not None, "holds: popped with payload")

    # ============================================================ G. customers/debts
    cid_c = db.upsert_customer({"name": "أحمد بن محمد", "phone": "0770111222",
                                "national_id": "", "address": "حي النصر",
                                "city": "سطيف", "credit_limit": 5000.0,
                                "notes": ""})
    cust = db.get_customer(cid_c)
    check(cust is not None and cust["name"] == "أحمد بن محمد",
          "customers: created + fetched")
    check(str(cust["code"]).strip() != "", "customers: auto code assigned")
    db.add_debt(cid_c, 500.0, "بيع آجل")
    db.pay_debt(cid_c, 200.0)
    cust2 = db.get_customer(cid_c)
    check(abs(float(cust2["debt"]) - 300.0) < 0.01,
          f"customers: debt 500-200=300 ({cust2['debt']})")
    ledger = db.customer_ledger(cid_c)
    check(len(ledger) >= 2, "customers: ledger rows recorded")

    # ============================================================ H. suppliers/purchases
    sup = db.upsert_supplier({"name": "مورد الوسط", "phone": "0551234567",
                              "address": "الجزائر", "notes": ""})
    p_before = db.get_product(p2id)
    pinv = db.save_purchase(sup, [{"id": p2id, "name": "سكر1كغ",
                                   "qty": 12, "cost": 420.0}], paid=1000.0)
    p_after = db.get_product(p2id)
    check(float(p_after["stock"]) == float(p_before["stock"]) + 12,
          "purchase: stock increased by qty")
    check(float(p_after["cost"]) == 420.0, "purchase: cost updated")
    sup_row = [x for x in db.list_suppliers() if x["id"] == sup]
    check(sup_row and float(sup_row[0]["debt"]) > 0,
          "purchase: unpaid remainder added to supplier debt")
    check(any(x["invoice_no"] == pinv for x in db.list_purchases()),
          "purchase: recorded in list")

    # ============================================================ I. expenses/cash
    eid = db.add_expense("كراء المحل", 300.0, "أجلة")
    check(any(x["id"] == eid for x in db.list_expenses()),
          "expenses: added + listed")
    db.cash_move("out", 50.0, "مصاريف صغيرة", 1)
    check(len(db.list_cash_moves()) >= 2, "cash: moves recorded (sale in/expense out)")
    db.close_session(1500.0)
    check(db.current_session() is None, "cash: session closed")
    check(len(db.list_sessions()) >= 1, "cash: sessions listed")

    # ============================================================ J. units
    db.upsert_unit("كيلو", "Kilo", 0)
    check(any(u["name_ar"] == "كيلو" for u in db.list_units()),
          "units: created + listed")
    check(db.unit_is_decimal("كيلو") is False, "units: integer unit flagged")
    db.upsert_unit("لتر", "Litre", 1)
    check(db.unit_is_decimal("لتر") is True, "units: decimal unit flagged")

    # ============================================================ K. auth
    db.set_user_password(1, "AuditPass#123")
    u = db.authenticate_user("admin", "AuditPass#123")
    check(u is not None and u.get("role") == "admin",
          "auth: bcrypt password verifies, role applied")
    check(db.authenticate_user("admin", "wrong-pass") is None,
          "auth: wrong password rejected")

    # ============================================================ L. low stock
    lows = db.low_stock(limit=50)
    check(isinstance(lows, list), "low_stock: query runs")

    # ============================================================ M. persistence
    # every db.* call closes its conn; reopen and verify data survived
    db.init_db()  # idempotent re-init (as after app restart)
    p_again = db.find_by_barcode("6130000000028")
    check(p_again is not None and float(p_again["stock"]) > 0,
          "persistence: data survives reopen (barcode+stock)")
    inv_again, _items_again = db.get_sale_by_invoice(invoice)
    check(inv_again is not None, "persistence: sale survives reopen")

    # ============================================================ N. backup/restore
    bak = _TMP / "backup.db"
    db.backup_db(bak)
    ok_b, msg_b = db.integrity_ok(bak)
    check(ok_b and bak.exists(), f"backup: created + verified ({msg_b})")
    db.set_db_path(_TMP / "restored.db")
    db.restore_db(bak)
    db.init_db()
    r = db.find_by_barcode("6130000000028")
    check(r is not None, "restore: data present in restored copy")
    db.set_db_path(_TMP / "test.db")  # back for final checks

    # ============================================================ O. paths
    check(str(db.DB_PATH).startswith(str(_TMP)),
          "paths: DB under isolated APPDATA, not install dir")
    if not legacy_existed:
        check(not (ROOT / "alasil.db").exists(),
              "paths: test never created alasil.db in install dir")

except Exception:
    traceback.print_exc()
    errors.append("unhandled exception (see traceback)")

print("=== DB TEST RESULT ===")
if errors:
    print(f"FAIL ({len(errors)}):")
    for e in errors:
        print(" -", e)
    sys.exit(1)
print("ALL OK")
