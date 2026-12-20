"""المرحلة3 — Migration 0002_warehouse_stock (بنية فقط — بلا نقل بيانات).

C1) checksums:0000/0001 بقيم مُثبّتة قبل إضافة0002 (إثبات عدم تغييرهما) +0002 من مصدره
R1) registry = [0000,0001,0002] بالضبط — لا0003+ إطلاقاً
R3) لا ربط المحرك بـinit_db: database.py/main.py لا يذكران run_migrations/migrations
S1) قاعدة جديدة: applied3 · الجدول + الفهرسان ·0 صف · لا products (لا نقل أصلاً) · MAIN
S2) قاعدة قديمة معزولة: منتجات (10 ·12.5 ·0 ·NULL) → بعد الترحيل الكامل:
    warehouse_stock **0 صف** (لا backfill) · بصمة products Identical · integrity ok
S4) القيود: CHECK سالب · NOT NULL · UNIQUE · FK مخزن/منتج · NO ACTION حذف · عشري12.5
S5) إعادة تشغيل: skipped3 · backup None · الصفوف محفوظة (بلا تكرار)
S6) Rollback: (أ) فشل اصطناعي بعد0002 → الفشل رُجع ·0002 وبياناته باقية
              (ب) DDL0002 داخل معاملة + خطأ + ROLLBACK → الجدول/Fهرس غائبان

عزل تام: APPDATA=tempfile قبل import database — لا قاعدة عميل إطلاقاً.
"""
import os
import sys
import sqlite3
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_m0002_")))

import database as db      # لبناء عيّنة قديمة معزولة فقط (بلا أي تعديل)
import migrations as mig

WORK = Path(tempfile.mkdtemp(prefix="step0002_"))
print(f"   [عزل] APPDATA={os.environ['APPDATA']}")
print(f"   [عزل] WORK={WORK}")

# ===== قيم checksum المُثبّتة قبل إضافة0002 (التُقطت من الملف قبل التعديل) =====
SHA_0000 = "0efad3d7456961c7994a754ef4ab2c4bf77e13f06db3a381c6c9dd166ce7c187"
SHA_0001 = "1250e4f0577f7a7c3b2878384359afb07fd7cae03b0c677fbfff323affd42c97"
SHA_0002 = "8ba13e0c21937ebfadb627e1ae7b326e63907be1f8d14f4dad4a6cc718f37358"

# warehouse_stock معتمدة في0002 — الباقون ممنوعون في هذه الخطوة
ERP_NOT_ALLOWED = (
    "audit_log,inventory_sessions,inventory_session_items,"
    "stock_transfers,stock_transfer_items,purchase_orders,"
    "purchase_order_items,purchase_receipts,purchase_receipt_items,"
    "loyalty_points,coupons,customer_tiers,promotions,"
    "sale_discount_lines,branches,sync_log,devices,product_batches"
).split(",")


def ok(msg):
    print(f"OK: {msg}")


def integrity(path) -> str:
    c = sqlite3.connect(str(path))
    try:
        r = c.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        c.close()
    assert r == "ok", f"integrity فشل لـ{path}: {r}"
    return r


def tables_of(path) -> set:
    c = sqlite3.connect(str(path))
    try:
        return {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        c.close()


def indexes_of(path) -> set:
    c = sqlite3.connect(str(path))
    try:
        return {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='index'"
            " AND tbl_name='warehouse_stock'")}
    finally:
        c.close()


def fingerprint(path) -> list:
    c = sqlite3.connect(str(path))
    try:
        return c.execute(
            "SELECT id, sku, barcode, name_ar, name_fr, category_id, price,"
            " cost, stock, unit, emoji, active FROM products ORDER BY id"
        ).fetchall()
    finally:
        c.close()


def wh_count(path) -> int:
    c = sqlite3.connect(str(path))
    try:
        return c.execute("SELECT COUNT(*) FROM warehouse_stock").fetchone()[0]
    finally:
        c.close()


def main():
    # ===== C1 + R1: السجل والchecksums =====
    versions = [m.version for m in mig.MIGRATIONS]
    assert versions == ["0000_preflight_data", "0001_warehouses",
                        "0002_warehouse_stock"], versions
    assert not any(v.startswith("0003") for v in versions), versions
    c0, c1, c2 = (m.checksum() for m in mig.MIGRATIONS)
    assert c0 == SHA_0000, f"checksum0000 تغيّر! {c0}"
    assert c1 == SHA_0001, f"checksum0001 تغيّر! {c1}"
    assert c2 == SHA_0002, f"checksum0002 غير متوقع {c2}"
    ok(f"checksums ثابتة:0000={c0[:12]}… ·0001={c1[:12]}… ·0002={c2[:12]}…"
       f" · registry={versions}")

    # ===== R3: لا ربط بـinit_db =====
    for fname in ("database.py", "main.py"):
        src = (ROOT / fname).read_text(encoding="utf-8")
        assert "run_migrations" not in src, f"{fname} يربط المحرك!"
        assert "import migrations" not in src, f"{fname} يستورد migrations!"
    ok("لا ربط: database.py/main.py لا يذكران run_migrations ولا migrations")

    # ===== S1) قاعدة جديدة =====
    new_db = WORK / "new.db"
    rep = mig.run_migrations(new_db)
    assert rep["applied"] == versions, rep
    assert rep["backup"], "لا نسخة احتياطية"
    tset = tables_of(new_db)
    assert "warehouse_stock" in tset, "الجدول غير موجود"
    assert {"idx_whstock_wh", "idx_whstock_product"} <= indexes_of(new_db), \
        indexes_of(new_db)
    assert wh_count(new_db) == 0, "قواعد جديدة بلا منتجات — صفوف =0 (بلا نقل)"
    assert "products" not in tset, "0002 أنشأ products! (ممنوع)"
    c = sqlite3.connect(str(new_db))
    n_mig = c.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    n_main = c.execute(
        "SELECT COUNT(*) FROM warehouses WHERE code='MAIN'").fetchone()[0]
    c.close()
    assert n_mig == 3 and n_main == 1, (n_mig, n_main)
    present = [n for n in ERP_NOT_ALLOWED if n in tset]
    assert not present, f"ERP غير معتمد أُنشئ: {present}"
    print(f"   integrity_check(new) = {integrity(new_db)}")
    ok(f"قاعدة جديدة: applied3 · الجدول + فهرسان ·0 صف · لا products · MAIN1")

    # ===== S2) قاعدة قديمة معزولة — بلا نقل + بصمة Identical =====
    db.init_db()
    legacy = Path(db.DB_PATH)
    c = sqlite3.connect(str(legacy))
    rows = [
        ("M-INT", "منتج صحيح", "prod int", 10.0, 5.0, 10),
        ("M-DEC", "منتج عشري", "prod dec", 12.5, 7.25, 12.5),
        ("M-ZERO", "منتج صفري", "prod zero", 3.0, 1.0, 0),
        ("M-NULL", "منتج null", "prod null", 8.0, 4.0, None),
    ]
    for sku, ar, fr, price, cost, stock in rows:
        c.execute(
            "INSERT INTO products (sku, name_ar, name_fr, price, cost, stock)"
            " VALUES (?,?,?,?,?,?)", (sku, ar, fr, price, cost, stock))
    c.commit()
    c.close()
    fp_before = fingerprint(legacy)
    assert len(fp_before) >= 4, len(fp_before)
    rep2 = mig.run_migrations(legacy)
    assert rep2["applied"] == versions, rep2
    fp_after = fingerprint(legacy)
    assert fp_before == fp_after, "بيانات products تغيّرت!"
    assert wh_count(legacy) == 0, \
        f"نُقلت بيانات! warehouse_stock={wh_count(legacy)} صف (النطاق بنية فقط)"
    tset2 = tables_of(legacy)
    present2 = [n for n in ERP_NOT_ALLOWED if n in tset2]
    assert not present2, present2
    print(f"   integrity_check(legacy) = {integrity(legacy)}")
    ok(f"قاعدة قديمة ({len(fp_before)} منتج): بصمة Identical · "
       f"warehouse_stock=0 صف (لا نقل) · لا ERP آخر")

    # ===== S4) القيود والفهارس والعشرية =====
    conn = sqlite3.connect(str(legacy))
    conn.execute("PRAGMA foreign_keys=ON")
    main_id = conn.execute(
        "SELECT id FROM warehouses WHERE code='MAIN'").fetchone()[0]
    pid = conn.execute(
        "SELECT id FROM products WHERE sku='M-DEC'").fetchone()[0]
    now = "2026-11-28 12:00:00"

    # عشري12.5 → REAL بالضبط
    conn.execute(
        "INSERT INTO warehouse_stock (warehouse_id, product_id, qty,"
        " updated_at) VALUES (?,?,?,?)", (main_id, pid, 12.5, now))
    v = conn.execute(
        "SELECT qty FROM warehouse_stock WHERE product_id=?", (pid,)
    ).fetchone()[0]
    assert v == 12.5, f"العشري ضاع: {v!r}"

    def expect_integrity(sql, args, label):
        try:
            conn.execute(sql, args)
        except sqlite3.IntegrityError as e:
            print(f"   [{label}] مرفوض: {str(e)[:70]}")
            return
        raise AssertionError(f"{label} لم يُرفض!")

    # CHECK سالب
    expect_integrity(
        "INSERT INTO warehouse_stock (warehouse_id,product_id,qty,updated_at)"
        " VALUES (?,?,?,?)", (main_id, pid, -1, now), "CHECK qty<0")
    # NOT NULL
    expect_integrity(
        "INSERT INTO warehouse_stock (warehouse_id,product_id,qty,updated_at)"
        " VALUES (?,?,?,?)", (main_id, pid, None, now), "NOT NULL qty")
    # UNIQUE تكرار نفس (مخزن، منتج)
    expect_integrity(
        "INSERT INTO warehouse_stock (warehouse_id,product_id,qty,updated_at)"
        " VALUES (?,?,?,?)", (main_id, pid, 1.0, now), "UNIQUE pair")
    # FK مخزن غائب
    expect_integrity(
        "INSERT INTO warehouse_stock (warehouse_id,product_id,qty,updated_at)"
        " VALUES (?,?,?,?)", (999999, pid, 1.0, now), "FK warehouse")
    # FK منتج غائب
    expect_integrity(
        "INSERT INTO warehouse_stock (warehouse_id,product_id,qty,updated_at)"
        " VALUES (?,?,?,?)", (main_id, 999999, 1.0, now), "FK product")
    # NO ACTION: حذف منتج مُشار إليه
    expect_integrity("DELETE FROM products WHERE id=?", (pid,), "NO ACTION delete")
    n_rows = conn.execute("SELECT COUNT(*) FROM warehouse_stock").fetchone()[0]
    conn.commit()
    conn.close()
    assert n_rows == 1, f"صفوف غير متوقعة: {n_rows}"
    assert {"idx_whstock_wh", "idx_whstock_product"} <= indexes_of(legacy)
    print(f"   integrity_check(constraints) = {integrity(legacy)}")
    ok("قيود: CHECK · NOT NULL · UNIQUE · FK×2 · NO ACTION حذف · "
       "12.5 عشري محفوظ · فهرسان موجودان")

    # ===== S5) إعادة تشغيل =====
    rep3 = mig.run_migrations(legacy)
    assert rep3["applied"] == [] and rep3["backup"] is None, rep3
    assert rep3["skipped"] == versions, rep3
    assert wh_count(legacy) == n_rows, "تكرار صفوف بعد إعادة التشغيل!"
    ok("إعادة تشغيل: skipped الثلاث · بلا Backup · الصفوف كما هي (بلا تكرار)")

    # ===== S6أ) فشل اصطناعي بعد0002 =====
    t_fail = mig.Migration(
        "T_fail_0002_test",
        sql="CREATE TABLE probe_0002 (x INTEGER);"
            " INSERT INTO no_such_zzz VALUES (1);")
    try:
        mig.run_migrations(legacy, migrations=list(mig.MIGRATIONS) + [t_fail])
        raise AssertionError("الترحيل الفاشل لم يوقف")
    except mig.MigrationError as e:
        assert "T_fail_0002_test" in str(e), str(e)
    c = sqlite3.connect(str(legacy))
    probe = c.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name='probe_0002'"
    ).fetchone()[0]
    applied = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err = c.execute(
        "SELECT COUNT(*) FROM migration_errors"
        " WHERE version='T_fail_0002_test'").fetchone()[0]
    c.close()
    assert probe == 0, "ROLLBACK فشل — probe باقٍ"
    assert applied == versions, applied
    assert err == 1, err
    assert wh_count(legacy) == n_rows, "بيانات0002 تأثرت بالفشل!"
    print(f"   integrity_check(after_fail) = {integrity(legacy)}")
    ok("فشل+Rollback بعد0002: الفاشل رُجع ·0000/0001/0002 وبياناتها باقية · "
       "migration_errors مسجَّل")

    # ===== S6ب) DDL0002 معاملاتي — رجوع كامل =====
    roll_db = WORK / "ddl_roll.db"
    conn = mig._connect(roll_db)
    conn.execute(mig.BEGIN_SQL)
    for st in mig.MIGRATIONS[2].statements():
        conn.execute(st)
    try:
        conn.execute("INSERT INTO no_such_zzz VALUES (1)")
        raise AssertionError("الخطأ الاصطناعي لم يقع")
    except sqlite3.Error:
        pass
    conn.execute("ROLLBACK")
    after = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','index')")}
    conn.close()
    assert "warehouse_stock" not in after, "DDL لم يُرجَع!"
    assert not ({"idx_whstock_wh", "idx_whstock_product"} & after), \
        "فهرسا0002 لم يُرجعا!"
    print(f"   integrity_check(ddl_roll) = {integrity(roll_db)}")
    ok("DDL0002 معاملاتي: خطأ بعد الإنشاء → ROLLBACK → الجدول والفهرسان غائبان")

    print("ALL OK")


if __name__ == "__main__":
    main()
