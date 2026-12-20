"""المرحلة3 — Migration 0003_audit_log (بنية + سياسات الحماية).

C1) registry = [0000..0004] بالضبط + checksums0000–0003 ثابتة (لم تتغيّر)
P1) التطابق: _AUDIT_0003_SQL مطابق لكتلة §3.2 في الوثيقة (بعد التعليقات والمسافات)
S1) قاعدة جديدة: applied4 · جدول13 عموداً +5 فهارس · integrity · لا triggers
    (بلا حذف تلقائي) · fingerprint المنتجات (13 عموداً بما فيها image) سليم
S2) قاعدة قديمة معزولة ببيانات متنوعة (منتجات/مبيعات/عملاء/مستخدمون/حركات):
    بصمة كل الجداول القائمة Identical قبل/بعد · audit_log فارغ · لا triggers
S4) القيود: NOT NULL على created_at/username/action/correlation_id/result
    + الافتراضيات عند الإدراج دونها + لا FK (user_id مرجعي بلا قيد) +
    لقطة username تبقى + correlation_id يجمع الصفوف
S5) إعادة تشغيل: skipped4 · السجلات الأصلية (audit) محفوظة
S6) Rollback: (أ) فشل محقَّن بعد0003 →0003 مطبَّق والفاشل رُجع
              (ب) جدول موجود غير مطابق → MigrationGateError + بلا تسجيل
                  + نص الجدول كما هو (بلا DROP)

عزل تام: APPDATA=tempfile قبل import database — لا قاعدة عميل إطلاقاً.
"""
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="alasil_m0003_")
os.environ["APPDATA"] = TMP
WORK = Path(tempfile.mkdtemp(prefix="step0003_"))
sys.path.insert(0, str(ROOT))

import migrations as mig  # noqa: E402

SHA_0000 = "0efad3d7456961c7994a754ef4ab2c4bf77e13f06db3a381c6c9dd166ce7c187"
SHA_0001 = "1250e4f0577f7a7c3b2878384359afb07fd7cae03b0c677fbfff323affd42c97"
SHA_0002 = "de8d1824cf90df9c7f0d461fe05dc61ca87983281e99af453dd1d94b4535fb2b"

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
    """بصمة كاملة (أعمدة + صفوف) لكل جدول — الإثبات أن لا شيء تغيّر."""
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
    """قاعدة قديمة معزولة ببيانات متنوعة (NULL/عشري/صفر) عبر init_db الفعلي."""
    import database as db
    db.set_db_path(str(path))
    db.init_db()
    c = sqlite3.connect(str(path))
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("INSERT OR IGNORE INTO users (id, username, display_name, pin,"
              " role) VALUES (7,'alice','أليس','1234','admin')")
    c.execute("INSERT OR IGNORE INTO categories (id, name_ar, name_fr)"
              " VALUES (1,'مشروبات','Boissons')")
    c.executemany(
        "INSERT INTO products (id, sku, barcode, name_ar, name_fr,"
        " category_id, price, cost, stock, unit, active)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,1)",
        [(91, "S91", "911", "منتج91", "P91", 1, 10.5, 4.25, 12, "قطعة"),
         (92, "S92", "922", "منتج92", "P92", 1, 3.0, 1.0, 0, "قطعة"),
         (93, "S93", None, "منتج93", "P93", None, 7.75, 2.5, None, "كيس")])
    c.execute("INSERT OR IGNORE INTO customers (id, code, name, phone)"
              " VALUES (91,'C91','عميل91','0555')")
    c.execute(
        "INSERT INTO sales (id, invoice_no, created_at, user_id,"
        " subtotal, discount, tax, total, paid, change_due, payment_method)"
        " VALUES (91,'INV-91','2026-01-0510:00:00',7,10.5,0,0,10.5,20,9.5,"
        "'cash')")
    c.execute("INSERT INTO sale_items (sale_id, product_id, name, qty, price)"
              " VALUES (91,91,'منتج91',1,10.5)")
    c.execute("INSERT INTO stock_moves (product_id, kind, qty, note, created_at)"
              " VALUES (91,'شراء',12,'','2026-01-0108:00:00')")
    c.commit()
    c.close()


def main():
    import database as db  # noqa: F401  (يُستدعى داخل build_legacy)

    # ===== C1: السجل والchecksums =====
    versions = [m.version for m in mig.MIGRATIONS]
    assert versions == ["0000_preflight_data", "0001_warehouses",
                        "0002_warehouse_stock",
                        "0003_audit_log", "0004_inventory",
                        "0005_transfers", "0006_purchase_orders",
 "0007_loyalty_promotions",
 "0008_branches_sync_devices",
 "0009_indexes_legacy",
 "0010_warehouse_backfill"], versions
    c0, c1, c2 = (m.checksum() for m in mig.MIGRATIONS[:3])
    assert c0 == SHA_0000, f"checksum0000 تغيّر! {c0}"
    assert c1 == SHA_0001, f"checksum0001 تغيّر! {c1}"
    assert c2 == SHA_0002, f"checksum0002 تغيّر! {c2}"
    ok(f"checksums0000–0002 ثابتة · registry={versions}")

    # ===== R3: لا ربط بـinit_db =====
    for fname in ("database.py", "main.py"):
        src = (ROOT / fname).read_text(encoding="utf-8")
        assert "run_migrations" not in src, f"{fname} يربط المحرك!"
    ok("لا ربط: database.py/main.py بلا run_migrations")

    # ===== P1: التطابق مع الوثيقة =====
    doc = (ROOT / "docs" / "ERP_2.0_DATABASE_DESIGN.md").read_text(
        encoding="utf-8")
    mm = re.search(r"```sql\n(-- 0003_audit_log.*?)```", doc, re.S)
    assert mm, "كتلة0003 غير موجودة في الوثيقة"

    def norm(s):
        s = "\n".join(l for l in s.splitlines()
                      if not l.strip().startswith("--"))
        return re.sub(r"\s+", " ", s).strip()

    assert norm(mig._AUDIT_0003_SQL) == norm(mm.group(1)), \
        "SQL0003 يخالف الوثيقة §3.2!"
    ok("تطابق الوثيقة: _AUDIT_0003_SQL = كتلة §3.2 (بعد تعليم التعليقات)")

    # ===== S1: قاعدة جديدة =====
    new = fresh_db("new.db")
    rep = mig.run_migrations(new)
    assert rep["applied"] == versions[:10], rep
    c = sqlite3.connect(str(new))
    cols = [r[1] for r in c.execute("PRAGMA table_info(audit_log)")]
    assert len(cols) == 13, cols
    idx = {r[1] for r in c.execute("PRAGMA index_list(audit_log)")}
    assert {"idx_audit_created", "idx_audit_user", "idx_audit_action",
            "idx_audit_corr", "idx_audit_entity"} <= idx, idx
    trig = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'"
                     " AND tbl_name='audit_log'").fetchone()[0]
    assert trig == 0, "يوجد trigger على audit_log — الحذف التلقائي ممنوع!"
    fks = c.execute("PRAGMA foreign_key_list(audit_log)").fetchall()
    assert fks == [], fks
    has_prod = c.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name='products'"
    ).fetchone()[0]
    c.close()
    print(f"   integrity_check(new) = {integrity(new)}")
    assert has_prod == 0, "مخطط تطبيقي لا يُنشأ من الترحيل!"
    ok("قاعدة جديدة: applied4 · جدول13عموداً ·5فهارس · صفر triggers ·"
       " صفر FK · بلا مخطط تطبيقي (init_db خارج الترحيل) · integrity ok")

    # ===== S2: قاعدة قديمة ببيانات متنوعة =====
    legacy = fresh_db("legacy.db")
    build_legacy(legacy)
    TABLES = ["products", "sales", "sale_items", "customers", "users",
              "stock_moves", "categories", "settings"]
    before = fingerprint(legacy, TABLES)
    rep2 = mig.run_migrations(legacy)
    assert rep2["applied"] == versions[:10], rep2
    after = fingerprint(legacy, TABLES)
    assert before == after, "بيانات قديمة تغيّرت!"
    c = sqlite3.connect(str(legacy))
    assert c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 0
    mine = c.execute("SELECT COUNT(*) FROM products"
                     " WHERE id IN (91,92,93)").fetchone()[0]
    assert mine == 3, mine
    trig = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'"
                     " AND tbl_name='audit_log'").fetchone()[0]
    assert trig == 0
    # NULL وعشري محفوظان كما هما (لم تُملأ أو تُحوَّل)
    r3 = c.execute("SELECT stock FROM products WHERE id=93").fetchone()[0]
    r1 = c.execute("SELECT price FROM products WHERE id=91").fetchone()[0]
    c.close()
    assert r3 is None and r1 == 10.5, (r3, r1)
    print(f"   integrity_check(legacy) = {integrity(legacy)}")
    ok("قاعدة قديمة: بصمة8جداول Identical · audit فارغ · NULL/عشري كما هما"
       " · صفر triggers")

    # ===== S4: القيود + لقطة username + correlation_id =====
    c = sqlite3.connect(str(legacy))
    c.execute("PRAGMA foreign_keys=ON")
    # NOT NULL صريح
    for stmt, label in [
        ("INSERT INTO audit_log (created_at, action) VALUES (NULL,'x')",
         "created_at"),
        ("INSERT INTO audit_log (created_at, action, username)"
         " VALUES ('t','x',NULL)", "username"),
        ("INSERT INTO audit_log (created_at, action) VALUES ('t',NULL)",
         "action"),
        ("INSERT INTO audit_log (created_at, action, correlation_id)"
         " VALUES ('t','x',NULL)", "correlation_id"),
        ("INSERT INTO audit_log (created_at, action, result)"
         " VALUES ('t','x',NULL)", "result"),
    ]:
        try:
            c.execute(stmt)
            raise AssertionError(f"NOT NULL {label} لم يُرفض")
        except sqlite3.IntegrityError as e:
            assert "NOT NULL" in str(e), (label, e)
    # الافتراضيات عند الإدراج دونها
    c.execute("INSERT INTO audit_log (created_at, action)"
              " VALUES ('2026-01-01','login')")
    row = c.execute("SELECT username, correlation_id, result, entity"
                    " FROM audit_log").fetchone()
    assert (row[0], row[1], row[2], row[3]) == ("", "", "ok", ""), row
    # user_id مرجعي بلا FK (سجل لمستخدم غير موجود) + لقطة username
    c.execute("INSERT INTO audit_log (created_at, action, user_id, username,"
              " correlation_id) VALUES ('t','sale',77,'ghost','CID-1')")
    c.execute("INSERT INTO audit_log (created_at, action, user_id, username,"
              " correlation_id) VALUES ('t','sale',77,'ghost','CID-1')")
    c.execute("INSERT INTO audit_log (created_at, action, user_id, username,"
              " correlation_id) VALUES ('t','login',7,'alice','CID-2')")
    same = c.execute("SELECT COUNT(*) FROM audit_log"
                     " WHERE correlation_id='CID-1'").fetchone()[0]
    ghost = c.execute("SELECT username FROM audit_log"
                      " WHERE user_id=77").fetchone()[0]
    c.execute("DELETE FROM users WHERE id=7")  # لقطة username تبقى
    left = c.execute("SELECT COUNT(*) FROM audit_log"
                     " WHERE user_id=7 AND username='alice'").fetchone()[0]
    c.commit()  # نُبقي سجلات audit (سندات S5) — المستخدم7 محذوف عمداً
    c.close()
    assert same == 2 and ghost == "ghost" and left == 1, (same, ghost, left)
    ok("قيود NOT NULL×5 · افتراضيات · لا FK (user_id مرجعي) · لقطة username"
       " تبقى بعد حذف المستخدم · correlation_id يجمع صفوف العملية")

    # ===== S5: إعادة تشغيل =====
    c = sqlite3.connect(str(legacy))
    n_before = c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    c.close()
    rep3 = mig.run_migrations(legacy)
    assert rep3["skipped"] == versions[:10] and not rep3["applied"], rep3
    c = sqlite3.connect(str(legacy))
    n_after = c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    c.close()
    assert n_after == n_before, (n_before, n_after)
    ok("إعادة تشغيل: skipped4 · سجلات audit محفوظة بلا تكرار")

    # ===== S6أ: فشل محقَّن بعد0003 =====
    t_fail = mig.Migration(
        version="T_fail_after_0003",
        sql="CREATE TABLE should_not_exist (x);"
            " SELECT * FROM no_such_table_here;")
    fail_db = fresh_db("fail.db")
    try:
        mig.run_migrations(fail_db,
                           migrations=list(mig.MIGRATIONS) + [t_fail])
        raise AssertionError("الفشل المحقَّن لم يُرفع كاستثناء")
    except mig.MigrationError as e:
        assert "T_fail_after_0003" in str(e), str(e)
        print(f"   الفشل المتوقع: {str(e)[:100]}…")
    c = sqlite3.connect(str(fail_db))
    applied4 = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err = c.execute("SELECT COUNT(*) FROM migration_errors"
                    " WHERE version='T_fail_after_0003'").fetchone()[0]
    gone = c.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name='should_not_exist'"
    ).fetchone()[0]
    c.close()
    assert applied4 == sorted(versions)[:10], applied4
    assert err == 1 and gone == 0, (err, gone)
    ok("فشل محقَّن بعد0003:0003 مطبَّق · الفاشل رُجع كاملاً · خطأ مسجَّل")

    # ===== S6ب: جدول موجود غير مطابق → بوابة =====
    bad = fresh_db("bad.db")
    c = sqlite3.connect(str(bad))
    c.execute("CREATE TABLE audit_log (id INTEGER PRIMARY KEY, action TEXT)"
              )  # أعمدة ناقصة + بلا فهارس
    c.execute("INSERT INTO audit_log (action) VALUES ('legacy-row')")
    c.commit()
    sql_before = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='audit_log'"
    ).fetchone()[0]
    c.close()
    try:
        mig.run_migrations(bad)
        raise AssertionError("البنية غير المطابقة لم تُوقف0003")
    except mig.MigrationError as e:
        assert "audit_log" in str(e) and "غير مطابقة" in str(e), str(e)
        print(f"   البوابة: {str(e)[:110]}…")
    c = sqlite3.connect(str(bad))
    applied_bad = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    sql_after = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='audit_log'"
    ).fetchone()[0]
    rows = c.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    err2 = c.execute("SELECT COUNT(*) FROM migration_errors"
                     " WHERE version='0003_audit_log'").fetchone()[0]
    has_prod = c.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name='products'"
    ).fetchone()[0]
    c.close()
    assert applied_bad == ["0000_preflight_data", "0001_warehouses",
                           "0002_warehouse_stock"], applied_bad
    assert sql_after == sql_before and rows == 1, "الجدول أُعيد إنشاؤه!"
    assert err2 == 1 and has_prod == 0, (err2, has_prod)
    print(f"   integrity_check(bad) = {integrity(bad)}")
    ok("بنية غير مطابقة: إيقاف + بلا تسجيل + نص الجدول وصفه الأصلي Identical"
       " (بلا DROP) + migration_errors مسجَّل")

    print("ALL OK")


if __name__ == "__main__":
    main()
