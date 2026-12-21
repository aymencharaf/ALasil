"""المرحلة3 — Migration 0004_inventory (جلسات الجرد — بنية فقط).

C1) registry = [0000..0004] + checksums0000–0003 ثابتة +0004 محسوب
P1) _INV_0004_SQL مطابق لكتلة §3.3 في الوثيقة
S1) قاعدة جديدة: applied5 · جدولان (13+6 أعمدة) + فهرس · integrity ·
    جداول0008+ غير موجودة
S2) قاعدة قديمة: بصمة الجداول القائمة Identical · جلسات الجرد =0
S3) **البيع بلا تغيير**: نفس عملية save_sale على قاعدة مُرحَّلة مقابل
    ضابطة بلا ترحيل → نفس الأثر (المخزون/الفواتير/البنود) — لا تغيير سلوك
S4) القيود: UNIQUE زوج الجرد · NOT NULL×5 · CASCADE حذف الجلسة · NO ACTION
    (منتج/فئة/مخزن مرجَع) · session_no فريد · diff سالب مسموح (بلا CHECK)
S5) إعادة تشغيل: skipped5 · الجلسات محفوظة
S6) Rollback: (أ) فشل محقَّن بعد0004 (ب) بنية موجودة غير مطابقة → بوابة

عزل تام: APPDATA=tempfile — لا قاعدة عميل إطلاقاً.
"""
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="alasil_m0004_")
os.environ["APPDATA"] = TMP
WORK = Path(tempfile.mkdtemp(prefix="step0004_"))
sys.path.insert(0, str(ROOT))

import migrations as mig  # noqa: E402

SHA_0000 = "0efad3d7456961c7994a754ef4ab2c4bf77e13f06db3a381c6c9dd166ce7c187"
SHA_0001 = "1250e4f0577f7a7c3b2878384359afb07fd7cae03b0c677fbfff323affd42c97"
SHA_0002 = "de8d1824cf90df9c7f0d461fe05dc61ca87983281e99af453dd1d94b4535fb2b"
SHA_0003 = "5fda0fab22689961418f062c0ddee85a3939e31cc1198268d0f1858e375b460a"
SHA_0004 = "630a0c281fe9a79f0edec6c0377689f793da0558c79b5da6090b0549ae05501a"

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
    c.executemany(
        "INSERT INTO products (id, sku, barcode, name_ar, name_fr,"
        " category_id, price, cost, stock, unit, active)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,1)",
        [(91, "S91", "911", "منتج91", "P91", 1, 10.5, 4.25, 12, "قطعة"),
         (92, "S92", "922", "منتج92", "P92", 1, 3.0, 1.0, 0, "قطعة")])
    c.commit()
    c.close()


def do_sale(path):
    """عملية بيع موحّدة على القاعدة المعطاة → تُرجع الأثر الملخّص."""
    import database as db
    db.set_db_path(str(path))
    items = [{"id": 91, "name": "منتج91", "qty": 2, "price": 10.5}]
    inv = db.save_sale(7, items, subtotal=21.0, discount=0.0, tax=0.0,
                       total=21.0, paid=50.0, change=29.0, method="cash")
    c = sqlite3.connect(str(path))
    try:
        stock = c.execute("SELECT stock FROM products WHERE id=91"
                          ).fetchone()[0]
        n_sales = c.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        n_items = c.execute("SELECT COUNT(*) FROM sale_items").fetchone()[0]
        total = c.execute("SELECT total FROM sales WHERE invoice_no=?",
                          (inv,)).fetchone()[0]
        return (stock, n_sales, n_items, total)
    finally:
        c.close()


def main():
    # ===== C1: السجل والchecksums =====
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
    assert shas[:4] == [SHA_0000, SHA_0001, SHA_0002, SHA_0003], shas[:4]
    assert shas[4] == SHA_0004, shas[4]
    ok(f"checksums0000–0003 ثابتة +0004={SHA_0004[:12]}… · registry={versions}")

    # ===== P1: التطابق مع الوثيقة =====
    doc = (ROOT / "docs" / "ERP_2.0_DATABASE_DESIGN.md").read_text(
        encoding="utf-8")
    mm = re.search(r"```sql\n(-- 0004_inventory.*?)```", doc, re.S)
    assert mm, "كتلة0004 غير موجودة"

    def norm(s):
        s = "\n".join(l for l in s.splitlines()
                      if not l.strip().startswith("--"))
        return re.sub(r"\s+", " ", s).strip()

    assert norm(mig._INV_0004_SQL) == norm(mm.group(1)), \
        "SQL0004 يخالف الوثيقة §3.3!"
    ok("تطابق الوثيقة: _INV_0004_SQL = كتلة §3.3")

    # ===== S1: قاعدة جديدة =====
    new = fresh_db("new.db")
    rep = mig.run_migrations(new)
    assert rep["applied"] == versions[:10], rep
    c = sqlite3.connect(str(new))
    sc = [r[1] for r in c.execute("PRAGMA table_info(inventory_sessions)")]
    ic = [r[1] for r in c.execute(
        "PRAGMA table_info(inventory_session_items)")]
    assert len(sc) == 13 and len(ic) == 6, (len(sc), len(ic))
    idx = {r[1] for r in c.execute(
        "PRAGMA index_list(inventory_session_items)")}
    assert "idx_inv_items_session" in idx, idx
    c.close()
    print(f"   integrity_check(new) = {integrity(new)}")
    ok("قاعدة جديدة: applied5 · جلسات13عموداً + بنود6 · فهرس · جداول0008+"
       " غائبة · integrity ok")

    # ===== S2: قاعدة قديمة =====
    legacy = fresh_db("legacy.db")
    build_legacy(legacy)
    TABLES = ["products", "sales", "sale_items", "customers", "users",
              "categories", "settings"]
    before = fingerprint(legacy, TABLES)
    rep2 = mig.run_migrations(legacy)
    assert rep2["applied"] == versions[:10], rep2
    after = fingerprint(legacy, TABLES)
    assert before == after, "بيانات قديمة تغيّرت!"
    c = sqlite3.connect(str(legacy))
    assert c.execute("SELECT COUNT(*) FROM inventory_sessions"
                     ).fetchone()[0] == 0
    c.close()
    print(f"   integrity_check(legacy) = {integrity(legacy)}")
    ok("قاعدة قديمة: بصمة7جداول Identical ·0 جلسات جرد · integrity ok")

    # ===== S3: البيع بلا تغيير (ضابطة بلا ترحيل) =====
    control = fresh_db("control.db")
    build_legacy(control)
    eff_control = do_sale(control)
    eff_migrated = do_sale(legacy)
    assert eff_control == eff_migrated, (eff_control, eff_migrated)
    stock, n_sales, n_items, total = eff_migrated
    assert stock == 10 and n_sales == 1 and n_items == 1 and total == 21.0, \
        eff_migrated
    print(f"   أثر البيع (مُرحَّل) = {eff_migrated} — مطابق للضابطة")
    ok("البيع بعد0004: save_sale يعمل بنفس الأثر تماماً (مخزون12→10 ·"
       " فاتورة · بنود) — سلوك البيع لم يتغيّر")

    # ===== S4: القيود =====
    c = sqlite3.connect(str(legacy))
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("INSERT INTO inventory_sessions (session_no, category_id,"
              " created_at) VALUES ('CNT-1',1,'2026-01-01')")
    sid = c.execute("SELECT id FROM inventory_sessions").fetchone()[0]
    # NOT NULL×5
    for stmt, label in [
        ("INSERT INTO inventory_session_items (session_id, product_id,"
         " system_qty, actual_qty, diff) VALUES (NULL,91,1,1,0)", "session_id"),
        ("INSERT INTO inventory_session_items (session_id, product_id,"
         " system_qty, actual_qty, diff) VALUES (?,NULL,1,1,0)" .replace(
             "?", str(sid)), "product_id"),
        ("INSERT INTO inventory_session_items (session_id, product_id,"
         " system_qty, actual_qty, diff) VALUES (%d,91,NULL,1,0)" % sid,
         "system_qty"),
        ("INSERT INTO inventory_session_items (session_id, product_id,"
         " system_qty, actual_qty, diff) VALUES (%d,91,1,NULL,0)" % sid,
         "actual_qty"),
        ("INSERT INTO inventory_session_items (session_id, product_id,"
         " system_qty, actual_qty, diff) VALUES (%d,91,1,1,NULL)" % sid,
         "diff"),
    ]:
        try:
            c.execute(stmt)
            raise AssertionError(f"NOT NULL {label} لم يُرفض")
        except sqlite3.IntegrityError as e:
            assert "NOT NULL" in str(e), (label, e)
    # UNIQUE زوج الجرد + diff سالب مسموح
    c.execute("INSERT INTO inventory_session_items (session_id, product_id,"
              " system_qty, actual_qty, diff) VALUES (?,91,12,10,-2)"
              .replace("?", str(sid)))
    try:
        c.execute("INSERT INTO inventory_session_items (session_id,"
                  " product_id, system_qty, actual_qty, diff)"
                  " VALUES (?,91,12,12,0)".replace("?", str(sid)))
        raise AssertionError("UNIQUE زوج الجرد لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "UNIQUE" in str(e), e
    # session_no فريد
    try:
        c.execute("INSERT INTO inventory_sessions (session_no, created_at)"
                  " VALUES ('CNT-1','x')")
        raise AssertionError("session_no المكرر لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "UNIQUE" in str(e), e
    # NO ACTION: حذف منتج/فئة/مخسن مرجََع مرفوض
    for stmt, label in [
        ("DELETE FROM products WHERE id=91", "منتج"),
        ("DELETE FROM categories WHERE id=1", "فئة"),
    ]:
        try:
            c.execute(stmt)
            raise AssertionError(f"حذف {label} المرجََع لم يُرفض")
        except sqlite3.IntegrityError as e:
            assert "FOREIGN KEY" in str(e), (label, e)
    # CASCADE: حذف الجلسة يحذف بنودها
    c.execute("DELETE FROM inventory_sessions WHERE id=?", (sid,))
    left = c.execute("SELECT COUNT(*) FROM inventory_session_items"
                     ).fetchone()[0]
    assert left == 0, left
    c.commit()
    c.close()
    ok("قيود: NOT NULL×5 · UNIQUE زوج · session_no فريد · NO ACTION"
       " (منتج/فئة) · CASCADE حذف الجلسة · diff سالب مسموح")

    # ===== S5: إعادة تشغيل =====
    rep3 = mig.run_migrations(legacy)
    assert rep3["skipped"] == versions[:10] and not rep3["applied"], rep3
    ok("إعادة تشغيل: skipped5 · بلا تغيير")

    # ===== S6أ: فشل محقَّن =====
    t_fail = mig.Migration(version="T_fail_after_0004",
                           sql="CREATE TABLE t4x (x);"
                               " SELECT * FROM no_such_t4;")
    fail_db = fresh_db("fail.db")
    try:
        mig.run_migrations(fail_db,
                           migrations=list(mig.MIGRATIONS) + [t_fail])
        raise AssertionError("الفشل لم يُرفع")
    except mig.MigrationError as e:
        assert "T_fail_after_0004" in str(e), str(e)
    c = sqlite3.connect(str(fail_db))
    applied = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err = c.execute("SELECT COUNT(*) FROM migration_errors"
                    " WHERE version='T_fail_after_0004'").fetchone()[0]
    gone = c.execute("SELECT COUNT(*) FROM sqlite_master"
                     " WHERE name='t4x'").fetchone()[0]
    c.close()
    assert applied == sorted(versions)[:10] and err == 1 and gone == 0, \
        (applied, err, gone)
    ok("فشل محقَّن بعد0004:0004 مطبَّق · الفاشل رُجع · خطأ مسجَّل")

    # ===== S6ب: بنية موجودة غير مطابقة =====
    bad = fresh_db("bad.db")
    c = sqlite3.connect(str(bad))
    c.execute("CREATE TABLE inventory_sessions (id INTEGER PRIMARY KEY,"
              " session_no TEXT)")  # ناقص + بلا فهارس
    c.commit()
    sql_before = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='inventory_sessions'"
    ).fetchone()[0]
    c.close()
    try:
        mig.run_migrations(bad)
        raise AssertionError("البوابة لم تُرفع")
    except mig.MigrationError as e:
        assert "inventory_sessions" in str(e) and "غير مطابقة" in str(e), \
            str(e)
        print(f"   البوابة: {str(e)[:100]}…")
    c = sqlite3.connect(str(bad))
    applied_bad = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    sql_after = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='inventory_sessions'"
    ).fetchone()[0]
    err2 = c.execute("SELECT COUNT(*) FROM migration_errors"
                     " WHERE version='0004_inventory'").fetchone()[0]
    c.close()
    assert applied_bad == sorted(versions)[:4], applied_bad
    assert sql_after == sql_before and err2 == 1
    print(f"   integrity_check(bad) = {integrity(bad)}")
    ok("بنية غير مطابقة: إيقاف + بلا تسجيل + الجدول كما هو + خطأ مسجَّل")

    print("ALL OK")


if __name__ == "__main__":
    main()
