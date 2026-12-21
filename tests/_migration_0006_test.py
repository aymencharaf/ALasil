"""المرحلة3 — Migration 0006_purchase_orders (المشتريات + الاستلام الجزئي).

C1) registry = [0000..0006] + checksums0000–0005 ثابتة +0006 محسوب
P1) _PO_0006_SQL مطابق لكتلة §3.5 في الوثيقة
S1) قاعدة جديدة: applied7 ·4جداول (11+7+9+7) · فهارسان · بلا جداول بعد0008 (0009=فهارس ·0010=بيانات)
S2) قاعدة قديمة: بصمة Identical ·0 أوامر شراء
S3) الاستلام الجزئي (شرط4.8): تراكم4+4+2 =10/10 · تجاوز مرفوض (CHECK) ·
    نفس البند في سند واحد مرفوض (UNIQUE) · نفس البند عبر سندات متعددة مسموح ·
    سند بلا PO (po_item_id NULL) متعدد مسموح · product_id NULL مسموح
S4) ذرّية: سند استلام+بنود داخل معاملة واحدة → ROLLBACK يمحو الكل ·
    NOT NULL · CASCADE حذف سند الاستلام · NO ACTION (PO بمورّد/استلام) ·
    فهارس idx_po_supplier + idx_po_items
S5) إعادة تشغيل: skipped7
S6) Rollback: فشل محقَّن + بوابة بنية غير مطابقة

عزل تام: APPDATA=tempfile — لا قاعدة عميل إطلاقاً.
"""
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="alasil_m0006_")
os.environ["APPDATA"] = TMP
WORK = Path(tempfile.mkdtemp(prefix="step0006_"))
sys.path.insert(0, str(ROOT))

import migrations as mig  # noqa: E402

SHA_0000 = "0efad3d7456961c7994a754ef4ab2c4bf77e13f06db3a381c6c9dd166ce7c187"
SHA_0001 = "1250e4f0577f7a7c3b2878384359afb07fd7cae03b0c677fbfff323affd42c97"
SHA_0002 = "de8d1824cf90df9c7f0d461fe05dc61ca87983281e99af453dd1d94b4535fb2b"
SHA_0003 = "5fda0fab22689961418f062c0ddee85a3939e31cc1198268d0f1858e375b460a"
SHA_0004 = "630a0c281fe9a79f0edec6c0377689f793da0558c79b5da6090b0549ae05501a"
SHA_0005 = "061a07a889b467f240342af04c359508ed9434f8486e60e121fbec321a3aef7a"
SHA_0006 = "bc3d3f7c87cfa32b6e61eaee9f9f476f7d6f731b19801de386760eade70718cd"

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
    import database as db
    db.set_db_path(str(path))
    db.init_db()
    c = sqlite3.connect(str(path))
    c.execute("INSERT OR IGNORE INTO users (id, username, display_name, pin,"
              " role) VALUES (7,'alice','أليس','1234','admin')")
    c.execute("INSERT OR IGNORE INTO categories (id, name_ar, name_fr)"
              " VALUES (1,'مشروبات','Boissons')")
    c.execute("INSERT OR IGNORE INTO suppliers (id, name) VALUES (91,'مورد91')")
    c.executemany(
        "INSERT INTO products (id, sku, barcode, name_ar, name_fr,"
        " category_id, price, cost, stock, unit, active)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,1)",
        [(91, "S91", "911", "منتج91", "P91", 1, 10.5, 4.25, 12, "قطعة")])
    c.commit()
    c.close()


def main():
    # ===== C1 =====
    versions = [m.version for m in mig.MIGRATIONS]
    assert versions == ["0000_preflight_data", "0001_warehouses",
                        "0002_warehouse_stock", "0003_audit_log",
                        "0004_inventory", "0005_transfers",
                        "0006_purchase_orders",
                        "0007_loyalty_promotions",
                        "0008_branches_sync_devices",
                        "0009_indexes_legacy",
                        "0010_warehouse_backfill"], versions
    shas = [m.checksum() for m in mig.MIGRATIONS]
    assert shas[:6] == [SHA_0000, SHA_0001, SHA_0002, SHA_0003, SHA_0004,
                        SHA_0005], shas[:6]
    assert shas[6] == SHA_0006, shas[6]
    ok(f"checksums0000–0005 ثابتة +0006={SHA_0006[:12]}… · registry={versions}")

    # ===== P1 =====
    doc = (ROOT / "docs" / "ERP_2.0_DATABASE_DESIGN.md").read_text(
        encoding="utf-8")
    mm = re.search(r"```sql\n(-- 0006_purchase_orders.*?)```", doc, re.S)
    assert mm, "كتلة0006 غير موجودة"

    def norm(s):
        s = "\n".join(l for l in s.splitlines()
                      if not l.strip().startswith("--"))
        return re.sub(r"\s+", " ", s).strip()

    assert norm(mig._PO_0006_SQL) == norm(mm.group(1)), \
        "SQL0006 يخالف الوثيقة §3.5!"
    ok("تطابق الوثيقة: _PO_0006_SQL = كتلة §3.5")

    # ===== S1 =====
    new = fresh_db("new.db")
    rep = mig.run_migrations(new)
    assert rep["applied"] == versions[:10], rep
    c = sqlite3.connect(str(new))
    for t, n in (("purchase_orders", 11), ("purchase_order_items", 7),
                 ("purchase_receipts", 9), ("purchase_receipt_items", 7)):
        cols = [r[1] for r in c.execute(f"PRAGMA table_info({t})")]
        assert len(cols) == n, (t, len(cols))
    idx_p = {r[1] for r in c.execute("PRAGMA index_list(purchase_orders)")}
    idx_i = {r[1] for r in c.execute(
        "PRAGMA index_list(purchase_order_items)")}
    assert "idx_po_supplier" in idx_p and "idx_po_items" in idx_i, (idx_p,
                                                                    idx_i)
    c.close()
    print(f"   integrity_check(new) = {integrity(new)}")
    ok("قاعدة חדשה: applied7 ·4جداول11+7+9+7 · فهارسان · بلا جداول بعد0008 (0009=فهارس ·0010=بيانات)"
       " · integrity ok")

    # ===== S2 =====
    legacy = fresh_db("legacy.db")
    build_legacy(legacy)
    TABLES = ["products", "sales", "customers", "users", "suppliers",
              "categories", "settings"]
    before = fingerprint(legacy, TABLES)
    rep2 = mig.run_migrations(legacy)
    assert rep2["applied"] == versions[:10], rep2
    after = fingerprint(legacy, TABLES)
    assert before == after, "بيانات قديمة تغيّرت!"
    c = sqlite3.connect(str(legacy))
    assert c.execute("SELECT COUNT(*) FROM purchase_orders"
                     ).fetchone()[0] == 0
    c.close()
    print(f"   integrity_check(legacy) = {integrity(legacy)}")
    ok("قاعدة قديمة: بصمة Identical ·0 أوامر شراء · integrity ok")

    # ===== S3 + S4: الاستلام الجزئي والذرّية =====
    c = sqlite3.connect(str(legacy))
    c.execute("PRAGMA foreign_keys=ON")
    # NOT NULL
    for stmt, label in [
        ("INSERT INTO purchase_orders (supplier_id, created_at)"
         " VALUES (91,'t')", "po_no"),
        ("INSERT INTO purchase_orders (po_no) VALUES ('PO-X')",
         "created_at"),
        ("INSERT INTO purchase_receipts (po_id) VALUES (NULL)", "receipt_no"),
        ("INSERT INTO purchase_receipts (receipt_no) VALUES ('R-X')",
         "received_at"),
        ("INSERT INTO purchase_order_items (po_id, qty_ordered)"
         " VALUES (1,1)", "name"),
        ("INSERT INTO purchase_receipt_items (receipt_id, name)"
         " VALUES (1,'x')", "qty"),
    ]:
        try:
            c.execute(stmt)
            raise AssertionError(f"NOT NULL {label} لم يُراجع")
        except sqlite3.IntegrityError as e:
            assert "NOT NULL" in str(e), (label, e)
    # إنشاء PO + بند qty_ordered=10
    c.execute("INSERT INTO purchase_orders (po_no, supplier_id, status,"
              " created_at) VALUES ('PO-1',91,'ordered','t')")
    po = c.execute("SELECT id FROM purchase_orders WHERE po_no='PO-1'"
                   ).fetchone()[0]
    c.execute("INSERT INTO purchase_order_items (po_id, product_id, name,"
              " qty_ordered, cost) VALUES (?,91,'منتج91',10,4.0)", (po,))
    it = c.execute("SELECT id FROM purchase_order_items WHERE po_id=?",
                   (po,)).fetchone()[0]
    # product_id NULL = منتج جديد مسموح
    c.execute("INSERT INTO purchase_order_items (po_id, product_id, name,"
              " qty_ordered) VALUES (?,NULL,'جديد',5)", (po,))
    # CHECK: qty_ordered<=0 مرفوض
    try:
        c.execute("INSERT INTO purchase_order_items (po_id, name, qty_ordered)"
                  " VALUES (?,'x',0)", (po,))
        raise AssertionError("qty_ordered=0 لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "CHECK" in str(e), e
    # استلام جزئي تراكمي:4 →8 →10
    for n, qty in enumerate((4, 4, 2), start=1):
        c.execute("INSERT INTO purchase_receipts (receipt_no, po_id,"
                  " received_at) VALUES (?,?,?)",
                  (f"RCPT-{n}", po, "t"))
        rid = c.execute("SELECT id FROM purchase_receipts"
                        " WHERE receipt_no=?", (f"RCPT-{n}",)).fetchone()[0]
        # نفس البند مرة واحدة في هذا السند
        c.execute("INSERT INTO purchase_receipt_items (receipt_id, po_item_id,"
                  " product_id, name, qty, cost)"
                  " VALUES (?,?,91,'منتج91',?,4)", (rid, it, qty))
        # منع التكرار داخل نفس السند (UNIQUE شرط4.7)
        try:
            c.execute("INSERT INTO purchase_receipt_items (receipt_id,"
                      " po_item_id, product_id, name, qty, cost)"
                      " VALUES (?,?,91,'x',1,1)", (rid, it))
            raise AssertionError("تكرار البند في السند لم يُرفض")
        except sqlite3.IntegrityError as e:
            assert "UNIQUE" in str(e), e
        # التراكم المشروط: qty_received + qty ≤ qty_ordered (شرط4.9)
        c.execute("UPDATE purchase_order_items SET qty_received ="
                  " qty_received + ? WHERE id=?", (qty, it))
    got = c.execute("SELECT qty_received FROM purchase_order_items"
                    " WHERE id=?", (it,)).fetchone()[0]
    assert got == 10, got
    # تجاوز الكمية المطلوبة → CHECK يرفض (فحص مباشر + فحص تراكمي)
    for stmt in (
        "UPDATE purchase_order_items SET qty_received = 11 WHERE id=%d" % it,
        "UPDATE purchase_order_items SET qty_received = qty_received + 1"
        " WHERE id=%d" % it,
    ):
        try:
            c.execute(stmt)
            raise AssertionError("تجاوز الكمية المطلوبة لم يُرفض")
        except sqlite3.IntegrityError as e:
            assert "CHECK" in str(e), e
    # سند بلا PO: بنود po_item_id NULL متعددة مسموحة (NULLs متمايزة)
    c.execute("INSERT INTO purchase_receipts (receipt_no, received_at)"
              " VALUES ('RCPT-NP','t')")
    rnp = c.execute("SELECT id FROM purchase_receipts WHERE receipt_no="
                    "'RCPT-NP'").fetchone()[0]
    for i in (1, 2):
        c.execute("INSERT INTO purchase_receipt_items (receipt_id, po_item_id,"
                  " product_id, name, qty) VALUES (?,NULL,91,?,1)",
                  (rnp, f"بند{i}"))
    # NO ACTION: حذف PO له استلام · حذف مورّد له PO
    for stmt, label in [
        (f"DELETE FROM purchase_orders WHERE id={po}", "PO له استلام"),
        ("DELETE FROM suppliers WHERE id=91", "مورّد له PO"),
    ]:
        try:
            c.execute(stmt)
            raise AssertionError(f"حذف {label} لم يُرفض")
        except sqlite3.IntegrityError as e:
            assert "FOREIGN KEY" in str(e), (label, e)
    # ذرّية: سند+بنود في معاملة واحدة → ROLLBACK يمحو الكل
    c.commit()
    c.isolation_level = None  # تحكم يدوي كامل للمعاملة
    c.execute("BEGIN")
    c.execute("INSERT INTO purchase_receipts (receipt_no, received_at)"
              " VALUES ('RCPT-ATOM','t')")
    ra = c.execute("SELECT id FROM purchase_receipts WHERE receipt_no="
                   "'RCPT-ATOM'").fetchone()[0]
    c.execute("INSERT INTO purchase_receipt_items (receipt_id, po_item_id,"
              " product_id, name, qty) VALUES (?,NULL,91,'x',1)", (ra,))
    c.execute("ROLLBACK")
    left = c.execute("SELECT COUNT(*) FROM purchase_receipts WHERE"
                     " receipt_no='RCPT-ATOM'").fetchone()[0]
    assert left == 0, "ROLLBACK لم يمحو سند الاستلام!"
    c.isolation_level = ""  # عودة للوضع الافتراضي لبقية الاختبار
    # CASCADE: حذف سند استلام يحذف بنوده
    c.execute("DELETE FROM purchase_receipts WHERE id=?", (rnp,))
    left2 = c.execute("SELECT COUNT(*) FROM purchase_receipt_items WHERE"
                      " receipt_id=?", (rnp,)).fetchone()[0]
    assert left2 == 0, f"CASCADE لم يعمل: {left2}"
    c.commit()
    c.close()
    print(f"   integrity_check(legacy بعد) = {integrity(legacy)}")
    ok("استلام جزئي4+4+2=10 · تجاوز مرفوض CHECK×2 · UNIQUE بند/سند ·"
       " سند بلا PO متعدد · ذرّية ROLLBACK · CASCADE · NO ACTION ·"
       " NOT NULL×6 · فهارسان")

    # ===== S5 =====
    rep3 = mig.run_migrations(legacy)
    assert rep3["skipped"] == versions[:10] and not rep3["applied"], rep3
    ok("إعادة تشغيل: skipped7 · بلا تغيير")

    # ===== S6أ =====
    t_fail = mig.Migration(version="T_fail_after_0006",
                           sql="CREATE TABLE t6x (x);"
                               " SELECT * FROM no_such_t6;")
    fail_db = fresh_db("fail.db")
    try:
        mig.run_migrations(fail_db,
                           migrations=list(mig.MIGRATIONS) + [t_fail])
        raise AssertionError("الفشل لم يُرفع")
    except mig.MigrationError as e:
        assert "T_fail_after_0006" in str(e), str(e)
    c = sqlite3.connect(str(fail_db))
    applied = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err = c.execute("SELECT COUNT(*) FROM migration_errors"
                    " WHERE version='T_fail_after_0006'").fetchone()[0]
    gone = c.execute("SELECT COUNT(*) FROM sqlite_master"
                     " WHERE name='t6x'").fetchone()[0]
    c.close()
    assert applied == sorted(versions)[:10] and err == 1 and gone == 0
    ok("فشل محقَّن بعد0006:0006 مطبَّق · الفاشل رُجع · خطأ مسجَّل")

    # ===== S6ب =====
    bad = fresh_db("bad.db")
    c = sqlite3.connect(str(bad))
    c.execute("CREATE TABLE purchase_orders (id INTEGER PRIMARY KEY,"
              " po_no TEXT)")  # ناقص
    c.commit()
    sql_before = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='purchase_orders'"
    ).fetchone()[0]
    c.close()
    try:
        mig.run_migrations(bad)
        raise AssertionError("البوابة لم تُرفع")
    except mig.MigrationError as e:
        assert "purchase_orders" in str(e) and "غير مطابقة" in str(e), str(e)
        print(f"   البوابة: {str(e)[:100]}…")
    c = sqlite3.connect(str(bad))
    applied_bad = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    sql_after = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='purchase_orders'"
    ).fetchone()[0]
    err2 = c.execute("SELECT COUNT(*) FROM migration_errors"
                     " WHERE version='0006_purchase_orders'").fetchone()[0]
    c.close()
    assert applied_bad == sorted(versions)[:6], applied_bad
    assert sql_after == sql_before and err2 == 1
    print(f"   integrity_check(bad) = {integrity(bad)}")
    ok("بنية غير مطابقة: إيقاف + بلا تسجيل + الجدول كما هو + خطأ مسجَّل")

    print("ALL OK")


if __name__ == "__main__":
    main()
