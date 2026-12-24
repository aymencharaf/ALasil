"""المرحلة3، الخطوة2 — Migration 0000 (البوابة) + 0001 (warehouses + MAIN).

تغطية (طلب المستخدم):
  T1) قاعدة جديدة — يُطبَّق0000+0001 · MAIN واحد · لا جدول ERP غير المعتمد
  T2) إعادة تنفيذ — بلا تكرار (skipped + MAIN ما زال1)
  T3) قاعدة قديمة فعلية معزولة — البيانات/البصمة Identical + integrity ok
  T4) stock = NULL — COALESCE يتجاوز + القيمة تبقى NULL (لا تعديل)
  T5) stock = 0 — يتجاوز + يبقى0
  T6) stock سالب — إيقاف قبل0001 (warehouses غير موجودة) + القيمة كما هي
      + migration_errors مسجَّل + schema_migrations فارغ + integrity ok
  T7) فشل Migration وRollback —0000/0001 مطبَّقان · الفاشل رُجع بالكامل
  T8) SQL المعتمد + السجل — المحتوى والقيود كما في الوثيقة
  T9) warehouses مسبقاً بسجل غير MAIN — WH-02 كما هو · MAIN بالكود بمعرف≠1 ·
      إعادة التنفيذ بلا تكرار ولا Backup
  T10) MAIN مسبقاً — INSERT OR IGNORE لا يكتب فوقه (بلا UPDATE) · إعادة تنفيذ نظيفة
  T6 معزَّز: هوية الجداول (لا DDL) + نص MigrationGateError في migration_errors

لا يُلمس: قاعدة العميل · main.py · database.py (لا استيراد تغيير) ·0002+.
"""
import os
import sys
import sqlite3
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# عزل تام: قاعدة مؤقتة — لا تُلمس قاعدة العميل إطلاقاً
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_m0001_")))

import database as db      # لبناء قاعدة قديمة فعلية فقط (استيراد بلا تعديل)
import migrations as mig

WORK = Path(tempfile.mkdtemp(prefix="step2_"))

# نطاق هذه الوحدة:0000+0001 فقط —0002 يُختبر في tests/_migration_0002_test.py
STEP2 = [m for m in mig.MIGRATIONS
         if m.version in ("0000_preflight_data", "0001_warehouses")]
assert [m.version for m in STEP2] == ["0000_preflight_data", "0001_warehouses"]

# كل جداول ERP المعتمد في الوثيقة — يُمنع إنشاء أي منها في هذه الخطوة
# عدا warehouses (المعتمد هنا)
ERP_NOT_ALLOWED = (
    "warehouse_stock", "audit_log", "stock_transfers", "stock_transfer_items",
    "inventory_sessions", "inventory_session_items", "purchase_orders",
    "purchase_order_items", "purchase_receipts", "purchase_receipt_items",
    "loyalty_points", "coupons", "customer_tiers", "promotions",
    "sale_discount_lines", "branches", "sync_log", "devices", "product_batches",
)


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


def fingerprint(path) -> list:
    """بصمة كاملة لبيانات المنتجات القديمة — أي تغيير = فشل الاختبار."""
    c = sqlite3.connect(str(path))
    try:
        return c.execute(
            "SELECT id, sku, barcode, name_ar, name_fr, category_id, price,"
            " cost, stock, unit, emoji, active FROM products ORDER BY id"
        ).fetchall()
    finally:
        c.close()


def main_rows(path) -> list:
    c = sqlite3.connect(str(path))
    try:
        return c.execute(
            "SELECT id, code, name, is_default, active FROM warehouses"
        ).fetchall()
    finally:
        c.close()


def clone(src, dst):
    a = sqlite3.connect(str(src))
    b = sqlite3.connect(str(dst))
    try:
        a.backup(b)
    finally:
        b.close()
        a.close()


def assert_no_erp(path, context):
    t = tables_of(path)
    present = [n for n in ERP_NOT_ALLOWED if n in t]
    assert not present, f"{context}: جداول ERP غير معتمدة أُنشئت: {present}"


def main():
    # ===== T8 مسبق: SQL المعتمد مطابق للتصميم =====
    sql = mig.MIGRATIONS[1].sql
    assert "CREATE TABLE IF NOT EXISTS warehouses" in sql
    assert "code TEXT UNIQUE NOT NULL" in sql
    assert "is_default INTEGER NOT NULL DEFAULT 0" in sql
    assert "INSERT OR IGNORE" in sql and "'MAIN'" in sql
    assert mig.MIGRATIONS[0].version == "0000_preflight_data"
    assert [m.version for m in mig.MIGRATIONS] == [
        "0000_preflight_data", "0001_warehouses", "0002_warehouse_stock",
        "0003_audit_log", "0004_inventory", "0005_transfers",
        "0006_purchase_orders",
        "0007_loyalty_promotions",
        "0008_branches_sync_devices",
        "0009_indexes_legacy",
        "0010_warehouse_backfill"]
    ok("SQL المعتمد + ترتيب السجل:0000 ←… ←0010")

    # ===== T1) قاعدة جديدة =====
    new_db = WORK / "new.db"
    rep = mig.run_migrations(new_db, migrations=STEP2)
    assert rep["applied"] == ["0000_preflight_data", "0001_warehouses"], rep
    assert rep["backup"], "لا نسخة احتياطية قبل0001"
    rows = main_rows(new_db)
    assert len(rows) == 1 and rows[0][1] == "MAIN" and rows[0][3] == 1, rows
    assert_no_erp(new_db, "جديدة")
    c = sqlite3.connect(str(new_db))
    n_mig = c.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    c.close()
    assert n_mig == 2, n_mig
    print(f"   integrity_check(new) = {integrity(new_db)}")
    ok(f"قاعدة جديدة:0000+0001 مطبَّقان · MAIN واحد ({rows[0][2]}) · "
       f"schema_migrations={n_mig} · لا جدول ERP آخر")

    # ===== T2) إعادة التنفيذ =====
    rep2 = mig.run_migrations(new_db, migrations=STEP2)
    assert rep2["applied"] == [] and rep2["backup"] is None, rep2
    assert rep2["skipped"] == ["0000_preflight_data", "0001_warehouses"], rep2
    rows2 = main_rows(new_db)
    assert len(rows2) == 1, f"MAIN تكرر! {rows2}"
    ok("إعادة التنفيذ: كلا الترحيلين تخطَّى · MAIN ما زال واحداً (بلا تكرار)")

    # ===== T3) قاعدة قديمة فعلية معزولة =====
    db.init_db()
    legacy = Path(db.DB_PATH)
    old = WORK / "old.db"
    clone(legacy, old)
    fp_before = fingerprint(old)
    assert len(fp_before) > 0, "قاعدة قديمة بلا منتجات"
    rep3 = mig.run_migrations(old, migrations=STEP2)
    assert rep3["applied"] == ["0000_preflight_data", "0001_warehouses"], rep3
    fp_after = fingerprint(old)
    assert fp_before == fp_after, "بيانات المنتجات القديمة تغيّرت!"
    assert_no_erp(old, "قديمة")
    print(f"   integrity_check(old) = {integrity(old)}")
    ok(f"قاعدة قديمة معزولة: {len(fp_before)} منتج — البصمة Identical قبل/بعد · "
       f"MAIN أُنشئ · لا ERP آخر")

    # ===== T4) stock = NULL =====
    null_db = WORK / "null.db"
    clone(legacy, null_db)
    c = sqlite3.connect(str(null_db))
    c.execute("UPDATE products SET stock=NULL WHERE id=(SELECT MIN(id) FROM products)")
    c.commit()
    target = c.execute("SELECT MIN(id) FROM products").fetchone()[0]
    c.close()
    rep4 = mig.run_migrations(null_db, migrations=STEP2)
    assert rep4["applied"] == ["0000_preflight_data", "0001_warehouses"], rep4
    c = sqlite3.connect(str(null_db))
    v = c.execute("SELECT stock FROM products WHERE id=?", (target,)).fetchone()[0]
    c.close()
    assert v is None, f"NULL عُدِّل إلى {v!r}"
    assert_no_erp(null_db, "NULL")
    print(f"   integrity_check(null) = {integrity(null_db)}")
    ok("stock=NULL: COALESCE(0) تجاوز البوابة + القيمة بقيت NULL (بلا تعديل)")

    # ===== T5) stock = 0 =====
    zero_db = WORK / "zero.db"
    clone(legacy, zero_db)
    c = sqlite3.connect(str(zero_db))
    c.execute("UPDATE products SET stock=0 WHERE id=(SELECT MIN(id) FROM products)")
    c.commit()
    target = c.execute("SELECT MIN(id) FROM products").fetchone()[0]
    c.close()
    rep5 = mig.run_migrations(zero_db, migrations=STEP2)
    assert rep5["applied"] == ["0000_preflight_data", "0001_warehouses"], rep5
    c = sqlite3.connect(str(zero_db))
    v = c.execute("SELECT stock FROM products WHERE id=?", (target,)).fetchone()[0]
    c.close()
    assert v == 0, v
    print(f"   integrity_check(zero) = {integrity(zero_db)}")
    ok("stock=0: تجاوز البوابة + القيمة بقيت0")

    # ===== T6) stock سالب — إيقاف قبل0001 =====
    neg_db = WORK / "neg.db"
    clone(legacy, neg_db)
    c = sqlite3.connect(str(neg_db))
    c.execute("UPDATE products SET stock=-3 WHERE id=(SELECT MIN(id) FROM products)")
    c.commit()
    c.close()
    fp_neg = fingerprint(neg_db)
    tables_before_neg = tables_of(neg_db)   # هوية الجداول قبل البوابة
    try:
        mig.run_migrations(neg_db, migrations=STEP2)
        raise AssertionError("الرصيد السالب لم يوقف الترحيل")
    except mig.MigrationError as e:
        assert "سالب" in str(e), str(e)
        print(f"   البوابة المتوقعة: {str(e)[:110]}…")
    tset = tables_of(neg_db)
    assert "warehouses" not in tset, "0001 نُفِّذ رغم البوابة!"
    assert fingerprint(neg_db) == fp_neg, "الرصيد السالب عُدِّل!"
    # إثبات "لا DDL": المضاف الوحيد = جداول التحكم المدمجة (لا warehouses ولا غيرها)
    added = tset - tables_before_neg
    assert added == {"schema_migrations", "migration_errors"}, added
    assert not (tables_before_neg - tset), "جداول قديمة اختفت!"
    c = sqlite3.connect(str(neg_db))
    n_mig = c.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    errs = c.execute("SELECT version, error FROM migration_errors").fetchall()
    c.close()
    assert n_mig == 0, f"schema_migrations يجب أن يكون فارغاً: {n_mig}"
    gate_errs = [e for e in errs if e[0] == "0000_preflight_data"]
    assert gate_errs, errs
    # النص يثبت هوية الخطأ كما سجّله الاتصال المستقل بعد ROLLBACK
    assert gate_errs[0][1].startswith("MigrationGateError:"), gate_errs[0][1]
    print(f"   integrity_check(negative) = {integrity(neg_db)}")
    ok("stock=-3: إيقاف قبل0001 · القيمة كما هي (-3) · لا DDL (المضاف جداول تحكم فقط) · "
       "schema_migrations فارغ · MigrationGateError مسجَّل باتصال مستقل")

    # ===== T7) فشل Migration وRollback (فشل اصطناعي اختباري — ليس ترحيل ERP) =====
    fail_db = WORK / "fail.db"
    t_fail = mig.Migration(
        "T_fail_step2_test",
        sql="CREATE TABLE tmp_should_rollback (x INTEGER); "
            "INSERT INTO no_such_zzz VALUES (1);")
    try:
        mig.run_migrations(fail_db, migrations=list(STEP2) + [t_fail])
        raise AssertionError("الترحيل الفاشل لم يوقف")
    except mig.MigrationError as e:
        assert "T_fail_step2_test" in str(e), str(e)
    c = sqlite3.connect(str(fail_db))
    has_tmp = c.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name='tmp_should_rollback'"
    ).fetchone()[0]
    applied = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err = c.execute(
        "SELECT version FROM migration_errors WHERE version='T_fail_step2_test'"
    ).fetchall()
    c.close()
    assert has_tmp == 0, "ROLLBACK فشل — الجدول التجريبي متبقٍ"
    assert applied == ["0000_preflight_data", "0001_warehouses"], applied
    assert err, "خطأ الفشل غير مسجَّل"
    rows_main = main_rows(fail_db)
    assert len(rows_main) == 1, rows_main
    print(f"   integrity_check(fail) = {integrity(fail_db)}")
    ok("فشل+Rollback: جدول الفاشل رُجع (0 صف) ·0000/0001 محفوظان · "
       "migration_errors مسجَّل · MAIN سليم")

    # ===== T9) warehouses موجودة مسبقاً بسجل غير MAIN (id مختلف عن1) =====
    pre_db = WORK / "pre_wh.db"
    c = sqlite3.connect(str(pre_db))
    c.execute(
        "CREATE TABLE warehouses (id INTEGER PRIMARY KEY,"
        " code TEXT UNIQUE NOT NULL, name TEXT NOT NULL,"
        " is_default INTEGER NOT NULL DEFAULT 0,"
        " active INTEGER NOT NULL DEFAULT 1,"
        " address TEXT DEFAULT '', created_at TEXT NOT NULL)")
    c.execute(
        "INSERT INTO warehouses (code,name,is_default,active,address,created_at)"
        " VALUES ('WH-02','مخزن فرعي',0,1,'السوق الرئيسي','2026-01-01 09:00:00')")
    c.commit()
    wh_before = c.execute(
        "SELECT id, code, name, is_default, active, address, created_at"
        " FROM warehouses").fetchall()
    tset_pre_before = tables_of(pre_db)
    c.close()
    rep9 = mig.run_migrations(pre_db, migrations=STEP2)
    assert rep9["applied"] == ["0000_preflight_data", "0001_warehouses"], rep9
    c = sqlite3.connect(str(pre_db))
    wh_after = c.execute(
        "SELECT id, code, name, is_default, active, address, created_at"
        " FROM warehouses ORDER BY id").fetchall()
    # الاسترجاع بـcode='MAIN' — لا افتراض id=1
    main_by_code = c.execute(
        "SELECT id, code, name, is_default, active FROM warehouses"
        " WHERE code='MAIN'").fetchall()
    c.close()
    assert len(wh_after) == 2, wh_after
    assert wh_after[0] == wh_before[0], "سجل WH-02 القديم تغيّر!"
    assert len(main_by_code) == 1, f"MAIN غير موجود بالكود: {main_by_code}"
    m_id, m_code, m_name, m_def, m_act = main_by_code[0]
    assert m_id != 1, "MAIN أخذ id=1 رغم وجود سجل سابق — افتراض مرفوض!"
    assert m_code == "MAIN" and m_def == 1 and m_act == 1, main_by_code
    assert "WH-02" not in {r[1] for r in main_by_code}
    assert_no_erp(pre_db, "warehouses مسبقة")
    # إعادة التنفيذ: بلا تكرار MAIN + بلا Backup غير ضروري
    rep9b = mig.run_migrations(pre_db, migrations=STEP2)
    assert rep9b["applied"] == [] and rep9b["backup"] is None, rep9b
    assert rep9b["skipped"] == ["0000_preflight_data", "0001_warehouses"], rep9b
    c = sqlite3.connect(str(pre_db))
    n_main = c.execute("SELECT COUNT(*) FROM warehouses WHERE code='MAIN'").fetchone()[0]
    c.close()
    assert n_main == 1, f"MAIN تكرر بعد إعادة التنفيذ: {n_main}"
    added_pre = tables_of(pre_db) - tset_pre_before
    assert added_pre == {"schema_migrations", "migration_errors"}, added_pre
    print(f"   integrity_check(pre_wh) = {integrity(pre_db)}")
    ok(f"warehouses مسبقة بسجل WH-02: بقي كما هو · MAIN بالكود بمعرف {m_id} "
       f"(≠1 — بلا افتراض id) · إعادة التنفيذ: بلا تكرار + بلا Backup")

    # ===== T10) MAIN موجود مسبقاً (INSERT OR IGNORE لا يكتب فوقه) =====
    mainpre_db = WORK / "main_pre.db"
    c = sqlite3.connect(str(mainpre_db))
    c.execute(
        "CREATE TABLE warehouses (id INTEGER PRIMARY KEY,"
        " code TEXT UNIQUE NOT NULL, name TEXT NOT NULL,"
        " is_default INTEGER NOT NULL DEFAULT 0,"
        " active INTEGER NOT NULL DEFAULT 1,"
        " address TEXT DEFAULT '', created_at TEXT NOT NULL)")
    c.execute(
        "INSERT INTO warehouses (code,name,is_default,active,address,created_at)"
        " VALUES ('MAIN','المخزن المركزي القديم',0,0,'عنوان قديم',"
        " '2025-06-15 08:30:00')")
    c.commit()
    main_before = c.execute(
        "SELECT id, code, name, is_default, active, address, created_at"
        " FROM warehouses WHERE code='MAIN'").fetchall()
    c.close()
    rep10 = mig.run_migrations(mainpre_db, migrations=STEP2)
    assert rep10["applied"] == ["0000_preflight_data", "0001_warehouses"], rep10
    c = sqlite3.connect(str(mainpre_db))
    main_after = c.execute(
        "SELECT id, code, name, is_default, active, address, created_at"
        " FROM warehouses WHERE code='MAIN'").fetchall()
    n_total = c.execute("SELECT COUNT(*) FROM warehouses").fetchone()[0]
    c.close()
    assert n_total == 1, f"MAIN تكرر أو أُضيف صف: {n_total}"
    assert main_after == main_before, "INSERT OR IGNORE كتب فوق MAIN القائم!"
    rep10b = mig.run_migrations(mainpre_db, migrations=STEP2)
    assert rep10b["applied"] == [] and rep10b["backup"] is None, rep10b
    c = sqlite3.connect(str(mainpre_db))
    n_total2 = c.execute("SELECT COUNT(*) FROM warehouses").fetchone()[0]
    c.close()
    assert n_total2 == 1, n_total2
    print(f"   integrity_check(main_pre) = {integrity(mainpre_db)}")
    ok("MAIN مسبقاً: القيمة القديمة Identical (بلا UPDATE) · صف واحد · "
       "إعادة التنفيذ بلا Backup ولا تكرار")

    print("ALL OK")


if __name__ == "__main__":
    main()
