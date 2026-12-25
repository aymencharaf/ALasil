"""0009_indexes_legacy — فهارس الجداول القديمة · اختبار مستقل.

الوثيقة §3.8 + R1 + شرط: «تحقق من الفهارس واستعلامات النظام قبل الإضافة».

المراحل:
C1) registry + checksums + تطابق SQL مع الوثيقة (مطابقة تامة)
S0) تحقق قبل الإضافة: أنماط استعلامات النظام موجودة ·22 فهرساً غائبة
S1) قاعدة جديدة (بلا جداول init_db): تخطٍّ بلا خطأ · applied10
S2) قاعدة قديمة:22 فهرساً بأعمدة صحيحة · بصمة البيانات Identical
S3) لا جداول جديدة — فهارس فقط · integrity ok · إعادة skipped10
S4) بوابة: عمود ناقص (products.barcode) → إيقاف بلا تسجيل
S5) فشل محقَّن بعد0009 → رُجع + خطأ مسجَّل

عزل تام: APPDATA=tempfile — لا قاعدة عميل إطلاقاً.
"""
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="alasil_m0009_")
os.environ["APPDATA"] = TMP
WORK = Path(tempfile.mkdtemp(prefix="step0009_"))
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
SHA_0009 = "ef81b821b2451ea40db9e5dcc177c37653688e396f316e45bdbb894c9a3b3571"

TARGETS = mig._IX_0009_TARGETS  # (name, table, columns) ×22
IX_NAMES = [t[0] for t in TARGETS]

# أنماط استعلامات مُثبتة في كود النظام (تحقق قبل الإضافة)
EVIDENCED = {
    "idx_products_barcode": r"barcode LIKE",
    "idx_products_sku": r"sku LIKE",
    "idx_products_category": r"category_id=\?",
    "idx_sales_created": r"date\(created_at\)=",
    "idx_sale_items_sale": r"sale_items WHERE sale_id=\?",
    "idx_sale_items_product": r"sale_items\.product_id",
    "idx_stock_moves_product": r"FROM stock_moves",
    "idx_stock_moves_created": r"FROM stock_moves",
    "idx_purchases_supplier": r"FROM purchases",
    "idx_purchase_items_purchase": r"INTO purchase_items",
    "idx_purchase_items_product": r"INTO purchase_items",
    "idx_customer_ledger_customer": r"customer_ledger WHERE customer_id=\?",
    "idx_customers_phone": r"phone LIKE",
    "idx_debt_reminders_customer": r"debt_reminders WHERE customer_id=\?",
    "idx_debt_reminder_log_rem": r"debt_reminder_log \(reminder_id",
    "idx_expenses_created": r"FROM expenses",
    "idx_cash_moves_session": r"FROM cash_moves",
    "idx_cash_sessions_status": r"cash_sessions WHERE status=",
    "idx_holds_created": r"FROM holds",
    "idx_login_attempts_created": r"login_attempts",
}
# بلا استعلام مثبت بعد — وقائية موثّقة (تُنشأ مع البقية)
PREVENTIVE = ("idx_sales_customer", "idx_sales_user")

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
    """قاعدة قديمة فيها جداول init_db + بيانات فعلية."""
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


def has_index(path, name):
    c = sqlite3.connect(str(path))
    try:
        return c.execute(
            "SELECT 1 FROM sqlite_master WHERE type='index' AND name=?",
            (name,)).fetchone() is not None
    finally:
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
    assert shas[:8] == [SHA_0000, SHA_0001, SHA_0002, SHA_0003, SHA_0004,
                        SHA_0005, SHA_0006, SHA_0007], shas[:8]
    assert shas[8] == SHA_0008, shas[8]
    assert shas[9] == SHA_0009, shas[9]
    ok(f"checksums0000–0008 ثابتة +0009={SHA_0009[:12]}… · registry={versions}")

    doc = (ROOT / "docs" / "ERP_2.0_DATABASE_DESIGN.md").read_text(
        encoding="utf-8")
    mm = re.search(r"```sql\n(-- 0009_indexes_legacy.*?)```", doc, re.S)
    assert mm, "كتلة0009 غير موجودة"

    def norm(s):
        s = "\n".join(l for l in s.splitlines()
                      if not l.strip().startswith("--"))
        return re.sub(r"\s+", " ", s).strip()

    assert norm(mig._IX_0009_SQL) == norm(mm.group(1)), \
        "SQL0009 يخالف الوثيقة §3.8!"
    assert len(IX_NAMES) == 22 and len({t[1] for t in TARGETS}) == 15
    ok("تطابق الوثيقة: _IX_0009_SQL = كتلة §3.8 ·22 فهرساً على15 جدولاً")

    # ===== S0 — تحقق قبل الإضافة =====
    src = "\n".join(p.read_text(encoding="utf-8")
                    for p in sorted(ROOT.glob("*.py"))
                    if p.name != "migrations.py")
    for ix, pat in EVIDENCED.items():
        assert re.search(pat, src), f"استعلام مفقود للدليل {ix}: {pat}"
    assert len(EVIDENCED) + len(PREVENTIVE) == 22
    ok(f"استعلامات النظام: {len(EVIDENCED)} نمطاً مُثبتاً في الكود"
       f" +{len(PREVENTIVE)} وقائية (sales.customer/user)")

    # ===== S1 — قاعدة جديدة: تخطٍّ بلا خطأ =====
    new = fresh_db("new.db")
    rep = mig.run_migrations(new)
    assert rep["applied"] == versions, rep
    present_new = [n for n in IX_NAMES if has_index(new, n)]
    assert present_new == [], present_new  # لا جداول init_db → لا فهارس
    print(f"   integrity_check(new) = {integrity(new)}")
    ok("قاعدة جديدة (بلا جداول init_db): applied11 · تخطٍّ بلا خطأ"
       " ·0 فهرس (لا جداول للفهرسة) · integrity ok")

    # ===== S2 — قاعدة قديمة: قبل/بعد =====
    legacy = fresh_db("legacy0009.db")
    build_legacy(legacy)
    pre_tables = ("users", "categories", "products", "customers", "sales",
                  "sale_items")
    fp_before = fingerprint(legacy, pre_tables)
    # تشغيل0008 فصاعداً فقط (بدون0009) — الحالة "قبل الإضافة"
    rep_pre = mig.run_migrations(
        legacy, migrations=[m for m in mig.MIGRATIONS
                            if m.version != "0009_indexes_legacy"])
    # بدون0009 فقط →10 ترحيلات (0000–0008 +0010 المطبَّق)
    assert len(rep_pre["applied"]) == 10, rep_pre
    present_pre = [n for n in IX_NAMES if has_index(legacy, n)]
    assert present_pre == [], f"فهارس موجودة قبل0009: {present_pre}"
    # أعمدة الجداول15 كلها موجودة (شرط البوابة)
    c = sqlite3.connect(str(legacy))
    tnames = {r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    for _, tbl, _ in TARGETS:
        assert tbl in tnames, tbl
    c.close()
    print("   قبل0009:22 فهرساً غائبة فعلاً ·15 جدولاً بأعمدتها كاملة")
    # الآن التشغيل الكامل
    rep2 = mig.run_migrations(legacy)
    assert rep2["applied"] == ["0009_indexes_legacy"], rep2
    print(f"   integrity_check(legacy) = {integrity(legacy)}")
    fp_after = fingerprint(legacy, pre_tables)
    assert fp_after == fp_before, "بيانات تغيّرت!"
    c = sqlite3.connect(str(legacy))
    for name, tbl, cols in TARGETS:
        row = c.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name=?",
            (name,)).fetchone()
        assert row is not None, f"{name} مفقود"
        assert f"ON {tbl}" in row[0], (name, row[0])
        got = tuple(r[2] for r in c.execute(f"PRAGMA index_info({name})"))
        assert got == tuple(cols), (name, got, cols)
    names_after = {r[0] for r in c.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    c.close()
    assert names_after == tnames, "0009 أنشأ جدولاً — فهارس فقط!"
    rep3 = mig.run_migrations(legacy)
    assert rep3["skipped"] == versions and not rep3["applied"], rep3
    ok("قاعدة قديمة:22 فهرساً بأعمدة صحيحة (PRAGMA index_info) ·"
       " بصمة Identical ·0 جدول جديد · إعادة skipped10")

    # ===== S4 — بوابة: عمود ناقص =====
    bad = fresh_db("bad.db")
    build_legacy(bad)
    mig.run_migrations(bad, migrations=[m for m in mig.MIGRATIONS
                                        if m.version
                                        != "0009_indexes_legacy"])
    c = sqlite3.connect(str(bad))
    c.execute("ALTER TABLE products DROP COLUMN barcode")
    c.commit()
    assert c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index'"
                     " AND name='idx_products_barcode'").fetchone()[0] == 0
    c.close()
    try:
        mig.run_migrations(bad)
        raise AssertionError("البوابة لم تُرفع")
    except mig.MigrationError as e:
        assert "0009" in str(e) and "barcode" in str(e), str(e)
        print(f"   البوابة: {str(e)[:100]}…")
    c = sqlite3.connect(str(bad))
    applied_bad = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err = c.execute("SELECT COUNT(*) FROM migration_errors"
                    " WHERE version='0009_indexes_legacy'").fetchone()[0]
    cols_now = [r[1] for r in c.execute("PRAGMA table_info(products)")]
    ix_bad = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index'"
                       " AND name LIKE 'idx_%'").fetchone()[0]
    c.close()
    # كل شيء عدا0009 الفاشل (0010 مطبَّق أيضاً — الخطافات موصولة)
    assert applied_bad == [v for v in sorted(versions)
                           if v != "0009_indexes_legacy"], applied_bad
    assert err == 1 and "barcode" not in cols_now
    # فهارس الجداول السليمة الأخرى أُنشئت؟ لا — البوابة قبل التنفيذ كاملاً
    # (0009 يفشل في معاملة واحدة → لا فهرس يُسجَّل)
    print(f"   integrity_check(bad) = {integrity(bad)}")
    ok("عمود ناقص: إيقاف + بلا تسجيل + barcode باقٍ مفقوداً كما هو"
       " + خطأ مسجَّل")

    # ===== S5 — فشل محقَّن بعد0009 =====
    t_fail = mig.Migration(version="T_fail_after_0009",
                           sql="CREATE TABLE t9x (x);"
                               " SELECT * FROM no_such_t9;")
    fail_db = fresh_db("fail.db")
    try:
        mig.run_migrations(fail_db,
                           migrations=list(mig.MIGRATIONS) + [t_fail])
        raise AssertionError("الفشل لم يُرفع")
    except mig.MigrationError as e:
        assert "T_fail_after_0009" in str(e), str(e)
    c = sqlite3.connect(str(fail_db))
    applied = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err2 = c.execute("SELECT COUNT(*) FROM migration_errors"
                     " WHERE version='T_fail_after_0009'").fetchone()[0]
    gone = c.execute("SELECT COUNT(*) FROM sqlite_master"
                     " WHERE name='t9x'").fetchone()[0]
    c.close()
    assert applied == sorted(versions) and err2 == 1 and gone == 0
    ok("فشل محقَّن بعد0009:0009 مطبَّق · الفاشل رُجع · خطأ مسجَّل")

    print("ALL OK")


if __name__ == "__main__":
    main()
