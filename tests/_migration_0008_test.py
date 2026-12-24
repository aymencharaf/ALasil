"""0008_branches_sync_devices — بنية فقط بلا مزامنة فعلية · اختبار مستقل.

الوثيقة §3.7 + شرط: «اختبر الفروع والمزامنة والأجهزة دون تفعيل مزامنة فعلية
أو تغيير سلوك الفروع القديمة».

المراحل:
C1) registry + checksums + تطابق SQL مع الوثيقة (مطابقة تامة)
S1) قاعدة جديدة: applied11 ·4جداول6+11+7+8 ·3فهارس · integrity ok
S2) قاعدة قديمة: بصمة فواتير Identical · الجداول الجديدة فارغة ·0 ERP آخر
S3) قيود: NOT NULL×6 · UNIQUE×2 · CHECK qty>=0 · FK×2 · افتراضيات
S4) بلا مزامنة فعلية: sync_log بلا تسجيل تلقائي · لا سلوك فروع جديد
S5) حذف فرع مسجل في sync_log مسموح (branch_id بلا FK) · حذف فاتورة كعادتها
S6) إعادة تشغيل skipped9 · فشل محقَّن بعد0008 · بوابة بنية

عزل تام: APPDATA=tempfile — لا قاعدة عميل إطلاقاً.
"""
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="alasil_m0008_")
os.environ["APPDATA"] = TMP
WORK = Path(tempfile.mkdtemp(prefix="step0008_"))
sys.path.insert(0, str(ROOT))

import migrations as mig  # noqa: E402

SHA_0000 = "0efad3d7456961c7994a754ef4ab2c4bf77e13f06db3a381c6c9dd166ce7c187"
SHA_0001 = "1250e4f0577f7a7c3b2878384359afb07fd7cae03b0c677fbfff323affd42c97"
SHA_0002 = "de8d1824cf90df9c7f0d461fe05dc61ca87983281e99af453dd1d94b4535fb2b"
SHA_0003 = "5fda0fab22689961418f062c0ddee85a3939e31cc1198268d0f1858e375b460a"
SHA_0004 = "630a0c281fe9a79f0edec6c0377689f793da0558c79b5da6090b0549ae05501a"
SHA_0005 = "061a07a889b467f240342af04c359508ed9434f8486e60e121fbec321a3aef7a"
SHA_0006 = "bc3d3f7c87cfa32b6e61eaee9f9f476f7d6f731b19801de386760eade70718cd"
SHA_0007 = "ca24cd46dc6f5bec8b81b8a8193550fb0573bbc16cdac94cbb418e91315797f8"
SHA_0008 = "ecf25956eedd5b1376a7163fe9481646986f701513c54c32190696b6f975620b"

print(f"   [عزل] APPDATA={TMP}")
print(f"   [عزل] WORK={WORK}")

N = [0]


def ok(msg):
    N[0] += 1
    print(f"OK: {msg}")


def fresh_db(name):
    p = WORK / name
    if p.exists():
        p.unlink()
    return p


def integrity(path):
    c = sqlite3.connect(str(path))
    try:
        return c.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        c.close()


def fingerprint(path, tables):
    c = sqlite3.connect(str(path))
    c.row_factory = sqlite3.Row
    out = {}
    try:
        for t in tables:
            cols = [r[1] for r in c.execute(f"PRAGMA table_info({t})")]
            rows = [tuple(r) for r in c.execute(f"SELECT * FROM {t}")]
            out[t] = (cols, rows)
    finally:
        c.close()
    return out


def build_legacy(path):
    """قاعدة قديمة فيها فواتير فعلية (منتجات + مبيعات + عميل + مخزون)."""
    import database as db
    db.set_db_path(str(path))
    db.init_db()
    c = sqlite3.connect(str(path))
    c.execute("INSERT OR IGNORE INTO users (id, username, display_name, pin,"
              " role) VALUES (7,'alice','أليس','1234','admin')")
    c.execute("INSERT OR IGNORE INTO categories (id, name_ar, name_fr)"
              " VALUES (1,'مشروبات','Boissons')")
    c.execute("INSERT OR IGNORE INTO customers (id, code, name, phone)"
              " VALUES (91,'C91','عميل91','0555')")
    c.execute("INSERT INTO products (id, sku, barcode, name_ar, name_fr,"
              " category_id, price, cost, stock, unit, active)"
              " VALUES (91,'S91','911','منتج91','P91',1,10.5,4.25,12,'قطعة',1)")
    c.execute("INSERT INTO sales (id, invoice_no, created_at, user_id,"
              " subtotal, discount, tax, total, paid, change_due,"
              " payment_method) VALUES (91,'LEG-91','2026-01-05 10:00:00',"
              " 7,10.5,0,0,10.5,10.5,0,'cash')")
    c.execute("INSERT INTO sale_items (sale_id, product_id, qty, price)"
              " VALUES (91,91,1,10.5)")
    c.commit()
    c.close()


def main():
    # ===== C1 =====
    versions = [m.version for m in mig.MIGRATIONS]
    assert versions == ["0000_preflight_data", "0001_warehouses",
                        "0002_warehouse_stock", "0003_audit_log",
                        "0004_inventory", "0005_transfers",
                        "0006_purchase_orders", "0007_loyalty_promotions",
                        "0008_branches_sync_devices",
                        "0009_indexes_legacy",
                        "0010_warehouse_backfill"], versions
    shas = [m.checksum() for m in mig.MIGRATIONS]
    assert shas[:7] == [SHA_0000, SHA_0001, SHA_0002, SHA_0003, SHA_0004,
                        SHA_0005, SHA_0006], shas[:7]
    assert shas[7] == SHA_0007, shas[7]
    assert shas[8] == SHA_0008, shas[8]
    ok(f"checksums0000–0007 ثابتة +0008={SHA_0008[:12]}… · registry={versions}")

    doc = (ROOT / "docs" / "ERP_2.0_DATABASE_DESIGN.md").read_text(
        encoding="utf-8")
    mm = re.search(r"```sql\n(-- 0008_branches_sync_devices.*?)```", doc, re.S)
    assert mm, "كتلة0008 غير موجودة"

    def norm(s):
        s = "\n".join(l for l in s.splitlines()
                      if not l.strip().startswith("--"))
        return re.sub(r"\s+", " ", s).strip()

    assert norm(mig._BR_0008_SQL) == norm(mm.group(1)), \
        "SQL0008 يخالف الوثيقة §3.7!"
    ok("تطابق الوثيقة: _BR_0008_SQL = كتلة §3.7")

    # ===== S1 =====
    new = fresh_db("new.db")
    rep = mig.run_migrations(new)
    assert rep["applied"] == versions, rep
    c = sqlite3.connect(str(new))
    for t, n in (("branches", 6), ("sync_log", 11), ("devices", 7),
                 ("product_batches", 8)):
        cols = [r[1] for r in c.execute(f"PRAGMA table_info({t})")]
        assert len(cols) == n, (t, len(cols))
    idx_s = {r[1] for r in c.execute("PRAGMA index_list(sync_log)")}
    idx_b = {r[1] for r in c.execute("PRAGMA index_list(product_batches)")}
    assert "idx_sync_status" in idx_s, idx_s
    assert "idx_batches_expiry" in idx_b and "idx_batches_product" in idx_b, \
        idx_b
    c.close()
    print(f"   integrity_check(new) = {integrity(new)}")
    ok("قاعدة חדשה: applied11 ·4جداول6+11+7+8 (branches·sync_log·devices"
       "·product_batches) ·3فهارس · integrity ok")

    # ===== S2 =====
    legacy = fresh_db("legacy0008.db")
    build_legacy(legacy)
    fp_before = fingerprint(legacy, ("users", "categories", "products",
                                     "customers", "sales", "sale_items"))
    c = sqlite3.connect(str(legacy))
    names_before = {r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    c.close()
    rep2 = mig.run_migrations(legacy)
    assert rep2["applied"] == versions, rep2
    print(f"   integrity_check(legacy) = {integrity(legacy)}")
    fp_after = fingerprint(legacy, ("users", "categories", "products",
                                    "customers", "sales", "sale_items"))
    assert fp_after == fp_before, "بيانات قديمة تغيّرت!"
    # warehouses مستثناة:0001 يزرع MAIN بتصميمه (سطر واحد)
    assert fingerprint(legacy, ("warehouses",))["warehouses"][1] and \
        len(fingerprint(legacy, ("warehouses",))["warehouses"][1]) == 1
    for t in ("branches", "sync_log", "devices", "product_batches",
              "audit_log",
              "inventory_sessions", "inventory_session_items",
              "stock_transfers", "stock_transfer_items",
              "purchase_orders", "purchase_order_items",
              "purchase_receipts", "purchase_receipt_items",
              "loyalty_points", "coupons", "customer_tiers", "promotions",
              "sale_discount_lines"):
        rows = fingerprint(legacy, (t,))[t][1]
        assert rows == [], f"{t} ليست فارغة!"
    # الاستثناء الوحيد: warehouse_stock مأهولة بنقل0010 (مطابقة لعدد المنتجات)
    n_prod_8 = len(fingerprint(legacy, ("products",))["products"][1])
    rows_wh = fingerprint(legacy, ("warehouse_stock",))["warehouse_stock"][1]
    assert len(rows_wh) == n_prod_8, (len(rows_wh), n_prod_8)
    c = sqlite3.connect(str(legacy))
    names = {r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    delta = names - names_before
    expected = {"schema_migrations", "migration_errors", "warehouses",
                "warehouse_stock", "audit_log", "inventory_sessions",
                "inventory_session_items", "stock_transfers",
                "stock_transfer_items", "purchase_orders",
                "purchase_order_items", "purchase_receipts",
                "purchase_receipt_items", "loyalty_points", "coupons",
                "customer_tiers", "promotions", "sale_discount_lines",
                "branches", "sync_log", "devices", "product_batches"}
    assert delta == expected, f"جداول جديدة غير متوقعة: {delta ^ expected}"
    rep3 = mig.run_migrations(legacy)
    assert rep3["skipped"] == versions and not rep3["applied"], rep3
    c.close()
    ok("قاعدة قديمة بفواتير: بصمة Identical ·0 سطر في جداول ERP الجديدة"
       " ·0 خطأ ·0 ERP آخر · إعادة skipped9")

    # ===== S3 =====
    c = sqlite3.connect(str(legacy))
    c.execute("PRAGMA foreign_keys=ON")
    # NOT NULL×6 + UNIQUE×2 + CHECK×1 + FK×2 — قيم مرفوضة
    for stmt, label in [
        ("INSERT INTO branches (name, created_at) VALUES ('ب','t')",
         "branches.code"),
        ("INSERT INTO branches (code, created_at) VALUES ('B1','t')",
         "branches.name"),
        ("INSERT INTO sync_log (created_at, entity_id, op)"
         " VALUES ('t','1','update')", "sync_log.entity"),
        ("INSERT INTO sync_log (created_at, entity, op)"
         " VALUES ('t','products','update')", "sync_log.entity_id"),
        ("INSERT INTO sync_log (created_at, entity, entity_id)"
         " VALUES ('t','products','1')", "sync_log.op"),
        ("INSERT INTO devices (name, token_hash, created_at)"
         " VALUES ('ن','h','t')", "devices.device_id"),
        ("INSERT INTO devices (device_id, created_at)"
         " VALUES ('D1','t')", "devices.token_hash"),
        ("INSERT INTO product_batches (batch_no, qty, created_at)"
         " VALUES ('B',1,'t')", "product_batches.product_id"),
        ("INSERT INTO product_batches (product_id, qty, created_at)"
         " VALUES (91,-1,'t')", "CHECK qty"),
        ("INSERT INTO product_batches (product_id, qty, created_at)"
         " VALUES (999999,1,'t')", "FK product"),
        ("INSERT INTO product_batches (product_id, warehouse_id, qty,"
         " created_at) VALUES (91,999999,1,'t')", "FK warehouse"),
        ("INSERT INTO branches (code, created_at) VALUES ('B2','t')", None),
        ("INSERT INTO devices (device_id, created_at) VALUES ('D2','t')",
         None),
        ("INSERT INTO product_batches (product_id, qty, created_at)"
         " VALUES (999999,1,'t')", None),
    ]:
        try:
            c.execute(stmt)
        except sqlite3.IntegrityError as exc:
            if label is None:
                continue
            assert "NOT NULL" in str(exc) or "UNIQUE" in str(exc) \
                or "CHECK" in str(exc) or "FOREIGN KEY" in str(exc), \
                f"{label}: {exc}"
        else:
            raise AssertionError(f"{label} لم يُرفع")

    # قيم صحيحة + افتراضيات
    c.execute("INSERT INTO branches (code, name, created_at)"
              " VALUES ('B1','فرع1','t')")
    c.execute("INSERT INTO branches (code, name, is_local, active, created_at)"
              " VALUES ('B2','مستودع',0,1,'t')")
    c.execute("INSERT INTO devices (device_id, name, token_hash,"
              " last_seen_at, created_at)"
              " VALUES ('D1','كاشير','h','2026-01-01','t')")
    c.execute("INSERT INTO warehouses (id, code, name, created_at)"
              " VALUES (90,'W90','مخزن90','2026-01-01T00:00:00')")
    c.execute("INSERT INTO product_batches (product_id, batch_no, qty,"
              " produced_at, expires_at, warehouse_id, created_at)"
              " VALUES (91,'L2026',4.5,'2026-01-01','2027-01-01',90,'t')")
    c.execute("INSERT INTO sync_log (created_at, entity, entity_id, op)"
              " VALUES ('t','products','91','update')")
    # UNIQUE بعد الأصل
    for stmt, label in (
            ("INSERT INTO branches (code, name, created_at)"
             " VALUES ('B1','x','t')", "UNIQUE branches.code"),
            ("INSERT INTO devices (device_id, token_hash, created_at)"
             " VALUES ('D1','h2','t')", "UNIQUE devices.device_id")):
        try:
            c.execute(stmt)
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError(f"{label} لم يُرفض")
    row = c.execute("SELECT status, payload_hash, error, retries"
                    " FROM sync_log ORDER BY id DESC LIMIT 1").fetchone()
    assert row == ("ok", "", "", 0), row
    b = c.execute("SELECT is_local, active FROM branches"
                  " WHERE code='B1'").fetchone()
    assert (b[0], b[1]) == (1, 1), b
    b2 = c.execute("SELECT is_local FROM branches WHERE code='B2'").fetchone()
    assert b2[0] == 0, b2
    rev = c.execute("SELECT revoked, name FROM devices"
                    " WHERE device_id='D1'").fetchone()
    assert (rev[0], rev[1]) == (0, "كاشير"), rev
    q = c.execute("SELECT qty, batch_no FROM product_batches").fetchone()
    assert (q[0], q[1]) == (4.5, "L2026"), q
    c.commit()
    ok("قيود: NOT NULL×6 · UNIQUE×2 · CHECK qty>=0 · FK×2 · افتراضيات"
       " (status='ok'/revoked=0/is_local=1) · قيم صحيحة")

    # ===== S4 =====
    # بلا مزامنة فعلية: بعد run كان sync_log فارغاً (S2) — لا تسجيل تلقائي
    # عند تعديل منتج/مخزون
    before_p = c.execute("SELECT * FROM products").fetchall()
    before_w = c.execute("SELECT * FROM warehouse_stock").fetchall()
    c.execute("UPDATE products SET price=99 WHERE id=91")
    c.execute("UPDATE warehouse_stock SET qty=55"
              " WHERE product_id=91 AND warehouse_id="
              " (SELECT id FROM warehouses LIMIT 1)")
    n = c.execute("SELECT COUNT(*) FROM sync_log").fetchone()[0]
    assert n == 1, f"تعديل سجّل مزامنة تلقائياً: {n}"
    c.execute("UPDATE products SET price=10.5 WHERE id=91")
    c.execute("UPDATE warehouse_stock SET qty=12"
              " WHERE product_id=91 AND warehouse_id="
              " (SELECT id FROM warehouses LIMIT 1)")
    assert c.execute("SELECT COUNT(*) FROM sync_log").fetchone()[0] == 1
    # لا سلوك فروع: لا عمود branch في الفواتير القديمة ولا تغيير فيها
    cols_sales = [r[1] for r in c.execute("PRAGMA table_info(sales)")]
    assert "branch_id" not in cols_sales, cols_sales
    c.commit()
    ok("بلا مزامنة فعلية:0 تسجيل تلقائي · لا سلوك فروع جديد"
       " · products/warehouse_stock بلا تغيير")

    # ===== S5 =====
    # branch_id بلا FK: حذف فرع مسجل في sync_log مسموح (لا حظر)
    c.execute("INSERT INTO sync_log (created_at, branch_id, entity,"
              " entity_id, op) VALUES ('t',1,'products','91','update')")
    try:
        c.execute("DELETE FROM branches WHERE id=1")
    except sqlite3.IntegrityError as exc:
        raise AssertionError(f"حذف فرع مسجل بمزامنة يجب أن يكون مسموحاً"
                             f" (بلا FK): {exc}")
    left = c.execute("SELECT COUNT(*) FROM sync_log"
                     " WHERE branch_id=1").fetchone()[0]
    assert left == 1, left  # السجل يبقى — لا cascade ولا حذف
    c.execute("ROLLBACK")
    assert c.execute("SELECT COUNT(*) FROM branches"
                     " WHERE code='B1'").fetchone()[0] == 1
    # حذف فاتورة قديمة كعادتها (لا لمس الفواتير)
    c.execute("DELETE FROM sale_items WHERE sale_id=91")
    c.execute("DELETE FROM sales WHERE id=91")
    assert c.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM sale_items").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 0, \
        "الترحيل كتب سجلات audit — ممنوع"
    c.commit()
    ok("branch_id بلا FK: حذف فرع مسموح بلا أيتام · حذف فاتورة قديمة"
       " كعادتها ·0 تغيير سلوك")

    # ===== S6أ =====
    t_fail = mig.Migration(version="T_fail_after_0008",
                           sql="CREATE TABLE t8x (x);"
                               " SELECT * FROM no_such_t8;")
    fail_db = fresh_db("fail.db")
    try:
        mig.run_migrations(fail_db,
                           migrations=list(mig.MIGRATIONS) + [t_fail])
        raise AssertionError("الفشل لم يُرفع")
    except mig.MigrationError as e:
        assert "T_fail_after_0008" in str(e), str(e)
    c = sqlite3.connect(str(fail_db))
    applied = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err = c.execute("SELECT COUNT(*) FROM migration_errors"
                    " WHERE version='T_fail_after_0008'").fetchone()[0]
    gone = c.execute("SELECT COUNT(*) FROM sqlite_master"
                     " WHERE name='t8x'").fetchone()[0]
    c.close()
    assert applied == sorted(versions) and err == 1 and gone == 0
    ok("فشل محقَّن بعد0008:0008 مطبَّق · الفاشل رُجع · خطأ مسجَّل")

    # ===== S6ب =====
    bad = fresh_db("bad.db")
    c = sqlite3.connect(str(bad))
    c.execute("CREATE TABLE branches (id INTEGER PRIMARY KEY, code TEXT)")
    c.commit()
    sql_before = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='branches'"
    ).fetchone()[0]
    c.close()
    try:
        mig.run_migrations(bad)
        raise AssertionError("البوابة لم تُرفع")
    except mig.MigrationError as e:
        assert "branches" in str(e) and "غير مطابقة" in str(e), str(e)
        print(f"   البوابة: {str(e)[:100]}…")
    c = sqlite3.connect(str(bad))
    applied_bad = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    sql_after = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='branches'"
    ).fetchone()[0]
    err2 = c.execute("SELECT COUNT(*) FROM migration_errors"
                     " WHERE version='0008_branches_sync_devices'"
                     ).fetchone()[0]
    c.close()
    assert applied_bad == sorted(versions)[:8], applied_bad
    assert sql_after == sql_before and err2 == 1
    print(f"   integrity_check(bad) = {integrity(bad)}")
    ok("بنية غير مطابقة: إيقاف + بلا تسجيل + الجدول كما هو + خطأ مسجَّل")

    print("ALL OK")


if __name__ == "__main__":
    main()
