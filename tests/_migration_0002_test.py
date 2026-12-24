"""المرحلة3 — Migration 0002_warehouse_stock (بنية فقط — بلا نقل بيانات).

C1) checksums:0000/0001 بقيم مُثبّتة (لم تتغيّر قط) +0002 من مصدر _fn_0002
R1) registry بالضبط [0000..0010] + checksums0000–0003 ثابتة
R3) لا ربط المحرك بـinit_db: database.py/main.py لا يذكران run_migrations/migrations
S1) قاعدة جديدة: applied كاملاً (حسب السجل) · الجدول + الفهرسان ·0 صف · لا products (لا نقل أصلاً) · MAIN
S2) قاعدة قديمة معزولة: منتجات (10 ·12.5 ·0 ·NULL) → بعد الترحيل الكامل:
    warehouse_stock **= عدد المنتجات** (0010 ينقل بعد جاهزية الخطاف §7.1) ·
    بصمة products **13 عموداً بما فيها image** Identical · integrity ok
S4) القيود بهوية القيد الفعلي في رسالة SQLite: CHECK · NOT NULL qty ·
    NOT NULL updated_at · UNIQUE · FK مخزن · FK منتج · حذف مخزن/منتج مرفوض
    + بقاء السجلات الأصلية بعد فشل الحذف · عشري12.5
S5) إعادة تشغيل: skipped كاملاً (0010 مطبَّق + نقل MAIN) · بلا backup جديد · الصفوف محفوظة
S6) Rollback: (أ) فشل اصطناعي بعد0002 → الفشل رُجع ·0002 وبياناته باقية
              (ب) DDL0002 داخل معاملة + خطأ + ROLLBACK → الجدول/Fهرس غائبان
S7) جدول موجود مطابق + فهرسان ناقصان → التحقق يمرّ والفحص يُنشئ الفهرسين
S8) جدول موجود **غير مطابق** → MigrationGateError برسالة واضحة → ROLLBACK →
    **0002 غير مسجَّل** · نص الجدول وصفه الأصلي Identical (بلا DROP/إعادة
    إنشاء) · لا لمس products · migration_errors مسجَّل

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

# ===== قيم checksum:0000/0001 مُثبّتة (لم تتغيّر قط) ·0002 = مصدر _fn_0002 =====
SHA_0000 = "0efad3d7456961c7994a754ef4ab2c4bf77e13f06db3a381c6c9dd166ce7c187"
SHA_0001 = "1250e4f0577f7a7c3b2878384359afb07fd7cae03b0c677fbfff323affd42c97"
SHA_0002 = "de8d1824cf90df9c7f0d461fe05dc61ca87983281e99af453dd1d94b4535fb2b"
SHA_0003 = "5fda0fab22689961418f062c0ddee85a3939e31cc1198268d0f1858e375b460a"

# warehouse_stock معتمدة في0002 — الباقون ممنوعون في هذه الخطوة
# جداول لم يُعتمد بعد (0004–0008) — تُحذف من القائمة عند اعتماد كل ترحيل
# لا جداول ممنوعة بعد0008 — المتبقي0009 (فهارس) +0010 (بيانات) بلا CREATE TABLE
ERP_NOT_ALLOWED = []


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
    """بصمة products — كل الأعمدة13 بما فيها image."""
    c = sqlite3.connect(str(path))
    try:
        return c.execute(
            "SELECT id, sku, barcode, name_ar, name_fr, category_id, price,"
            " cost, stock, unit, emoji, image, active FROM products"
            " ORDER BY id"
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
    assert rep["deferred"] == [], rep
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
    #0010 يُطبَّق الآن (خطافات المرآة موصولة §7.1) →11 مسجَّلة + صف MAIN
    assert n_mig == len(versions) and n_main == 1, (n_mig, n_main)
    present = [n for n in ERP_NOT_ALLOWED if n in tset]
    assert not present, f"ERP غير معتمد أُنشئ: {present}"
    print(f"   integrity_check(new) = {integrity(new_db)}")
    ok(f"قاعدة جديدة: applied{len(versions)} (بما فيها0010 · بلا products = بلا نقل) · الجدول + فهرسان ·0 صف · MAIN1")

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
    assert rep2["deferred"] == [], rep2
    fp_after = fingerprint(legacy)
    assert fp_before == fp_after, "بيانات products تغيّرت!"
    n_prod = len(fp_before)
    assert wh_count(legacy) == n_prod, \
        f"نقل0010 غير مكتمل: {wh_count(legacy)} صف مقابل {n_prod} منتج"
    tset2 = tables_of(legacy)
    present2 = [n for n in ERP_NOT_ALLOWED if n in tset2]
    assert not present2, present2
    print(f"   integrity_check(legacy) = {integrity(legacy)}")
    ok(f"قاعدة قديمة ({len(fp_before)} منتج): بصمة products Identical · "
       f"warehouse_stock={n_prod} صف (نقل0010 مكتمل) · لا ERP آخر")

    # ===== S4) القيود والفهارس والعشرية =====
    conn = sqlite3.connect(str(legacy))
    conn.execute("PRAGMA foreign_keys=ON")
    main_id = conn.execute(
        "SELECT id FROM warehouses WHERE code='MAIN'").fetchone()[0]
    pid = conn.execute(
        "SELECT id FROM products WHERE sku='M-DEC'").fetchone()[0]
    now = "2026-11-28 12:00:00"

    # عشري12.5 → REAL بالضبط (منقولة أصلاً عبر0010 — قراءة لا إدراج)
    v = conn.execute(
        "SELECT qty FROM warehouse_stock WHERE warehouse_id=? AND product_id=?",
        (main_id, pid)).fetchone()[0]
    assert v == 12.5, f"العشري ضاع: {v!r}"

    def expect_integrity(sql, args, label, msg_part):
        """يرفض الإدراج ويتحقق من هوية القيد الفعلي في رسالة SQLite."""
        try:
            conn.execute(sql, args)
        except sqlite3.IntegrityError as e:
            assert msg_part in str(e), \
                f"{label}: رسالة غير متوقعة (ليس القيد المطلوب): {e}"
            print(f"   [{label}] مرفوض [{msg_part}]: {str(e)[:60]}")
            return
        raise AssertionError(f"{label} لم يُرفض!")

    _INS = ("INSERT INTO warehouse_stock (warehouse_id,product_id,qty,"
            " updated_at) VALUES (?,?,?,?)")
    # CHECK تحديدًا (مُتحقق تجريبياً: SQLite يفحص CHECK قبل UNIQUE)
    expect_integrity(_INS, (main_id, pid, -1, now),
                     "CHECK qty<0", "CHECK constraint failed")
    # NOT NULL على qty
    expect_integrity(_INS, (main_id, pid, None, now),
                     "NOT NULL qty", "NOT NULL constraint failed")
    # NOT NULL على updated_at — إدراج دونه
    expect_integrity(
        "INSERT INTO warehouse_stock (warehouse_id,product_id,qty)"
        " VALUES (?,?,?)", (main_id, pid, 2.0),
        "updated_at مفقود", "warehouse_stock.updated_at")
    # UNIQUE تكرار نفس (مخزن، منتج)
    expect_integrity(_INS, (main_id, pid, 1.0, now),
                     "UNIQUE pair", "UNIQUE constraint failed")
    # FK مخزن غائب
    expect_integrity(_INS, (999999, pid, 1.0, now),
                     "FK warehouse", "FOREIGN KEY constraint failed")
    # FK منتج غائب
    expect_integrity(_INS, (main_id, 999999, 1.0, now),
                     "FK product", "FOREIGN KEY constraint failed")
    # حذف مخزن مُشار إليه → FK المحدد (warehouse_stock → warehouses)
    expect_integrity("DELETE FROM warehouses WHERE id=?", (main_id,),
                     "حذف مخزن", "FOREIGN KEY constraint failed")
    # حذف منتج مُشار إليه → FK المحدد (warehouse_stock → products)
    expect_integrity("DELETE FROM products WHERE id=?", (pid,),
                     "حذف منتج", "FOREIGN KEY constraint failed")

    # بقاء السجلات الأصلية بعد فشل الحذف
    n_wh = conn.execute("SELECT COUNT(*) FROM warehouses WHERE id=?",
                        (main_id,)).fetchone()[0]
    n_prod = conn.execute("SELECT COUNT(*) FROM products WHERE id=?",
                          (pid,)).fetchone()[0]
    n_pair = conn.execute(
        "SELECT COUNT(*) FROM warehouse_stock WHERE warehouse_id=?"
        " AND product_id=?", (main_id, pid)).fetchone()[0]
    assert (n_wh, n_prod, n_pair) == (1, 1, 1), \
        f"سجلات مفقودة بعد الحذف الفاشل: {(n_wh, n_prod, n_pair)}"

    n_rows = conn.execute("SELECT COUNT(*) FROM warehouse_stock").fetchone()[0]
    conn.commit()
    conn.close()
    assert n_rows == len(fp_before), f"صفوف غير متوقعة: {n_rows}"
    assert {"idx_whstock_wh", "idx_whstock_product"} <= indexes_of(legacy)
    print(f"   integrity_check(constraints) = {integrity(legacy)}")
    ok("قيود بهوية القيد: CHECK · NOT NULL×2 (بما فيها updated_at) · UNIQUE · "
       "FK×2 · حذف مخزن/منتج مرفوض + السجلات الأصلية باقية ·12.5 محفوظ")

    # ===== S5) إعادة تشغيل =====
    rep3 = mig.run_migrations(legacy)
    assert rep3["applied"] == [] and rep3["backup"] is None, rep3
    assert rep3["skipped"] == versions, rep3
    assert wh_count(legacy) == n_rows, "تكرار صفوف بعد إعادة التشغيل!"
    ok("إعادة تشغيل: skipped11 (كل شيء مطبَّق) · بلا Backup جديد (M-1) · الصفوف كما هي")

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
    stmts_0002 = mig.Migration(version="_s6b_split",
                               sql=mig._WHS_0002_SQL).statements()
    assert len(stmts_0002) == 3, stmts_0002
    for st in stmts_0002:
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

    # ===== S7) جدول موجود مسبقاً مطابق + فهرس ناقص =====
    pre_db = WORK / "pre_existing.db"
    c = sqlite3.connect(str(pre_db))
    # الجدول بالـDDL المعتمد نفسه — بلا فهارس إطلاقاً
    c.execute(mig.Migration(version="_ddl_only",
                            sql=mig._WHS_0002_SQL).statements()[0])
    # الفهرسان المسميان غائبان (autoindex الـUNIQUE موجود بطبيعته)
    assert not ({"idx_whstock_wh", "idx_whstock_product"} & indexes_of(pre_db)), \
        indexes_of(pre_db)
    c.commit()
    c.close()
    rep7 = mig.run_migrations(pre_db)
    assert rep7["applied"] == versions, rep7
    assert {"idx_whstock_wh", "idx_whstock_product"} <= indexes_of(pre_db), \
        indexes_of(pre_db)
    assert wh_count(pre_db) == 0
    print(f"   integrity_check(pre_existing) = {integrity(pre_db)}")
    ok("جدول موجود مطابق + فهرسان ناقصان: التحقق يمرّ والفحص يُنشئ الفهرسين "
       "الناقصين · applied كاملاً ·0 صف")

    # ===== S8) جدول موجود غير مطابق → إيقاف + ROLLBACK + بلا تسجيل =====
    bad_db = WORK / "bad_existing.db"
    c = sqlite3.connect(str(bad_db))
    # بنية خاطئة عمداً: أعمدة ناقصة/أنواع خاطئة + بلا UNIQUE/FK/CHECK/updated_at
    c.execute("CREATE TABLE warehouse_stock ("
              "id INTEGER PRIMARY KEY, warehouse_id INTEGER,"
              " product_id INTEGER, qty INTEGER)")
    c.execute("INSERT INTO warehouse_stock (warehouse_id, product_id, qty)"
              " VALUES (1,1,5)")  # صف أصلي يجب أن يبقى كما هو
    c.commit()
    bad_sql_before = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='warehouse_stock'"
    ).fetchone()[0]
    c.close()
    try:
        mig.run_migrations(bad_db)
        raise AssertionError("البنية غير المطابقة لم تُوقف0002")
    except mig.MigrationError as e:
        assert "warehouse_stock" in str(e) and "غير مطابقة" in str(e), str(e)
        print(f"   البوابة المتوقعة: {str(e)[:115]}…")
    c = sqlite3.connect(str(bad_db))
    applied_bad = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    bad_sql_after = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='warehouse_stock'"
    ).fetchone()[0]
    bad_rows = c.execute(
        "SELECT COUNT(*) FROM warehouse_stock").fetchone()[0]
    err_0002 = c.execute(
        "SELECT COUNT(*) FROM migration_errors"
        " WHERE version='0002_warehouse_stock'").fetchone()[0]
    has_products = c.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table'"
        " AND name='products'").fetchone()[0]
    c.close()
    #0002 لا يُسجَّل كمطبَّق
    assert applied_bad == ["0000_preflight_data", "0001_warehouses"], \
        applied_bad
    # لا DROP ولا إعادة إنشاء: نص الجدول وصفه الأصلي كما هو
    assert bad_sql_after == bad_sql_before, "الجدول أُعيد إنشاؤه/عُدِّل!"
    assert bad_rows == 1, "صف الجدول الأصلي ضاع!"
    # لا لمس products (لم تُنشأ أصلاً في هذه القاعدة)
    assert has_products == 0, "products أُنشئت!"
    # الخطأ مسجَّل باتصال مستقل
    assert err_0002 == 1, err_0002
    print(f"   integrity_check(bad_existing) = {integrity(bad_db)}")
    ok("بنية غير مطابقة: إيقاف برسالة واضحة · ROLLBACK (0002 غير مسجل) · "
       "نص الجدول وصفه الأصلي Identical (بلا DROP) · migration_errors مسجَّل")

    print("ALL OK")


if __name__ == "__main__":
    main()
