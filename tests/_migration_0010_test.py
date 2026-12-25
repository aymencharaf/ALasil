"""0010_warehouse_backfill — نقل الأرصدة إلى MAIN (آخر مرحلة · مؤجَّل).

الوثيقة §6.2 + §7.1/§7.2 + شرط: «لا Backfill إلا بتأكيد آلية مزامنة
سليمة + تحقق كل منتج بهامش 1e-6 + عدم فقدان NULL/القيم العشرية».

المراحل:
C1) registry + checksums + تطابق SQL مع §6.2 + سياسة OR-IGNORE
S1) واقع اليوم: خطافات المرآة موصولة في database.py → _sync_ready() = True
    (شرط §7.1: التفعيل يسبق النقل — محقق بالبناء)
S2) قاعدة جديدة:0010 مطبَّق (بلا products = بلا نقل) — بلا خطأ
S3) قاعدة قديمة:0010 يُطبَّق وينقل إلى MAIN · إعادة التشغيل skipped
    بلا لمس البيانات · لا خطأ في migration_errors
S4) آليات النقل (استدعاء مباشر): تغطية كاملة · هامش 1e-6 · صفرية NULL ·
    كسر عشرية3.3333333333 Identical · products Identical · idempotent
S5) فشل التحقق ⇒ استثناء + ROLLBACK بلا جزئية
S6) _fn_0010 يرفض بدون جاهزية (محاكاة) — MigrationDeferredError
S7) المحرك: إعادة تشغيل skipped كاملاً · البيانات محفوظة
S8) فشل محقَّن بعد0010 → رُجع + خطأ مسجَّل

عزل تام: APPDATA=tempfile — لا قاعدة عميل إطلاقاً.
"""
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="alasil_m0010_")
os.environ["APPDATA"] = TMP
WORK = Path(tempfile.mkdtemp(prefix="step0010_"))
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
SHA_0010 = "dcb96a6ecc53f766a980b89b151fe7685de3f7b529ddc31f132c5ea053f7fecc"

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


def wh_rows(path):
    c = sqlite3.connect(str(path))
    try:
        return c.execute(
            "SELECT warehouse_id, product_id, qty FROM warehouse_stock"
            " ORDER BY product_id").fetchall()
    finally:
        c.close()


def build_legacy(path):
    """قاعدة قديمة بمنتجات بمخزون متنوع: عشري · NULL · صفر · كسر طويل."""
    import database as db
    db.set_db_path(str(path))
    db.init_db()
    c = sqlite3.connect(str(path))
    c.execute("INSERT OR IGNORE INTO users (id, username, display_name, pin,"
              " role) VALUES (7,'alice','أليس','1234','admin')")
    c.execute("INSERT OR IGNORE INTO categories (id, name_ar, name_fr)"
              " VALUES (1,'مشروبات','Boissons')")
    rows = [
        (91, "S91", "منتج91", 12.5),      # عشري
        (92, "S92", "منتج92", None),      # NULL →0
        (93, "S93", "منتج93", 0),         # صفر صريح
        (94, "S94", "منتج94", 3.3333333333),  # كسر طويل — لا يُفقد
    ]
    for pid, sku, name, stock in rows:
        c.execute("INSERT INTO products (id, sku, barcode, name_ar, name_fr,"
                  " category_id, price, cost, stock, unit, active)"
                  " VALUES (?,?,?,?,?,1,10.0,4.0,?,'قطعة',1)",
                  (pid, sku, str(pid), name, name, stock))
    c.commit()
    c.close()


def mismatch_count(conn):
    """نفس استعلام التحقق1e-6 داخل0010 — للقراءة الخارجية."""
    main = conn.execute(
        "SELECT id FROM warehouses WHERE code='MAIN'").fetchone()[0]
    return conn.execute(
        "SELECT COUNT(*) FROM products p WHERE NOT EXISTS ("
        "  SELECT 1 FROM warehouse_stock s"
        "  WHERE s.warehouse_id = ? AND s.product_id = p.id"
        "    AND ABS(s.qty - COALESCE(p.stock, 0)) < 1e-6)",
        (main,)).fetchone()[0]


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
    assert shas[:9] == [SHA_0000, SHA_0001, SHA_0002, SHA_0003, SHA_0004,
                        SHA_0005, SHA_0006, SHA_0007, SHA_0008], shas[:9]
    assert shas[9] == SHA_0009, shas[9]
    assert shas[10] == SHA_0010, shas[10]
    ok(f"checksums0000–0009 ثابتة +0010={SHA_0010[:12]}… · registry={len(versions)}")

    doc = (ROOT / "docs" / "ERP_2.0_DATABASE_DESIGN.md").read_text(
        encoding="utf-8")
    sec = doc.split("#### `0010_warehouse_backfill`")[1]
    mm = re.search(r"```sql\n(.*?)```", sec, re.S)
    assert mm, "كتلة0010 غير موجودة"

    def norm(s):
        s = "\n".join(l for l in s.splitlines()
                      if not l.strip().startswith("--"))
        return re.sub(r"\s+", " ", s).strip()

    assert norm(mig._BKF_0010_SQL) == norm(mm.group(1)), \
        "SQL0010 يخالف الوثيقة §6.2!"

    # سياسة OR-IGNORE + منع لمس products (§6.2/شرط5.11)
    up = mig._BKF_0010_SQL.upper()
    assert up.count("OR IGNORE") == 1, up.count("OR IGNORE")
    assert "INSERT OR IGNORE INTO WAREHOUSES" in up
    assert not re.search(r"INSERT OR IGNORE INTO WAREHOUSE_STOCK", up)
    assert re.search(r"INSERT INTO WAREHOUSE_STOCK", up)
    assert "UPDATE PRODUCTS" not in up and "DELETE FROM PRODUCTS" not in up
    ok("تطابق الوثيقة §6.2 · OR-IGNORE لصف MAIN فقط (ممنوع على الأرصدة)"
       " · لا UPDATE/DELETE على products")

    # ===== S1 — واقع اليوم: الخطافات موصولة ⇒ الجاهزية True =====
    ready, why = mig._sync_ready()
    assert ready is True, f"الخطافات موصولة لكن الجاهزية False: {why}"
    print(f"   _sync_ready() = True — {why or 'خطافات database.py + warehouses.py موجودة'}")
    ok("شرط §7.1/§7.2: خطافات المرآة موصولة في database.py → الجاهزية True"
       " (التفعيل يسبق النقل — محقق بالبناء)")

    # ===== S2 — قاعدة جديدة: deferred بلا خطأ =====
    new = fresh_db("new.db")
    rep = mig.run_migrations(new)
    assert rep["applied"] == versions, rep
    assert rep["deferred"] == [], rep
    c = sqlite3.connect(str(new))
    applied = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err0010 = c.execute("SELECT COUNT(*) FROM migration_errors"
                        " WHERE version='0010_warehouse_backfill'"
                        ).fetchone()[0]
    n_wh_new = c.execute("SELECT COUNT(*) FROM warehouse_stock"
                         ).fetchone()[0]
    c.close()
    assert "0010_warehouse_backfill" in applied
    assert err0010 == 0, err0010
    assert n_wh_new == 0, "قاعدة بلا products — لا نقل إطلاقاً!"
    print(f"   integrity_check(new) = {integrity(new)}")
    ok("قاعدة جديدة (بلا products): applied11 بما فيها0010 · بلا نقل"
       " (حارس الجدول الغائب) · بلا خطأ في migration_errors")

    # ===== S3 — قاعدة قديمة: deferred + لا نقل إطلاقاً =====
    legacy = fresh_db("legacy0010.db")
    build_legacy(legacy)
    fp_before = fingerprint(legacy, ("products", "customers", "sales"))
    rep2 = mig.run_migrations(legacy)
    assert rep2["applied"] == versions, rep2
    assert rep2["deferred"] == [], rep2
    print(f"   integrity_check(legacy) = {integrity(legacy)}")
    fp_mid = fingerprint(legacy, ("products", "customers", "sales"))
    assert fp_mid == fp_before, "البيانات القديمة تغيّرت!"
    rows_mid = wh_rows(legacy)
    c = sqlite3.connect(str(legacy))
    n_prod_mid = c.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    c.close()
    assert len(rows_mid) == n_prod_mid, \
        f"نقل0010 غير مكتمل: {len(rows_mid)} صف مقابل {n_prod_mid} منتج"
    c = sqlite3.connect(str(legacy))
    err0010 = c.execute("SELECT COUNT(*) FROM migration_errors"
                        " WHERE version='0010_warehouse_backfill'"
                        ).fetchone()[0]
    applied2 = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    c.close()
    assert err0010 == 0 and "0010_warehouse_backfill" in applied2
    # إعادة التشغيل: skipped كاملاً — بلا نقل مكرر وبلا خطأ
    rep3 = mig.run_migrations(legacy)
    assert rep3["skipped"] == versions and not rep3["applied"], rep3
    assert rep3["deferred"] == [], rep3
    assert rep3["backup"] is None, \
        "لا معلَّق → لا نسخة (M-1)"
    fp_after = fingerprint(legacy, ("products", "customers", "sales"))
    assert fp_after == fp_before, "إعادة التشغيل لمست البيانات!"
    assert wh_rows(legacy) == rows_mid, "إعادة التشغيل كرّرت/غيّرت الأرصدة!"
    ok(f"قاعدة قديمة:0010 مطبَّق + نقل{n_prod_mid}/{n_prod_mid} إلى MAIN · "
       "إعادة تشغيل skipped11 بلا تكرار · بصمة البيانات القديمة Identical ·"
       " لا خطأ مسجَّل")

    # ===== S4 — آليات النقل (استدعاء مباشر — بعد التجاوز اليدوي للبوابة) =====
    c = sqlite3.connect(str(legacy))
    products_fp = fingerprint(legacy, ("products",))["products"]
    c.isolation_level = None  # تحكم يدوي — نمط0006
    c.execute("BEGIN")
    try:
        mig._backfill_0010(c)
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    rows = wh_rows(legacy)
    n_products = c.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    assert len(rows) == n_products, (len(rows), n_products)
    main_id = c.execute("SELECT id FROM warehouses WHERE code='MAIN'"
                        ).fetchone()[0]
    assert all(r[0] == main_id for r in rows), rows
    assert mismatch_count(c) == 0, "هامش1e-6 مخترق!"
    # صفرية NULL + كسر عشري طويل Identical
    q = dict((r[1], r[2]) for r in rows)
    assert q[92] == 0, q[92]                 # NULL → صفر
    assert q[91] == 12.5, q[91]
    assert q[93] == 0, q[93]
    assert q[94] == 3.3333333333, repr(q[94])  # عشرية محفوظة بالضبط
    # SUMs متطابقة
    s_p = c.execute("SELECT COALESCE(SUM(COALESCE(stock,0)),0)"
                    " FROM products").fetchone()[0]
    s_w = c.execute("SELECT COALESCE(SUM(qty),0) FROM warehouse_stock"
                    " WHERE warehouse_id=?", (main_id,)).fetchone()[0]
    assert abs(s_p - s_w) < 1e-9, (s_p, s_w)
    # products Identical — لا UPDATE/INSERT إطلاقاً
    assert fingerprint(legacy, ("products",))["products"] == products_fp, \
        "products تغيّرت!"
    # idempotent — استدعاء ثانٍ بلا تكرار
    n1 = c.execute("SELECT COUNT(*) FROM warehouse_stock").fetchone()[0]
    c.execute("BEGIN")
    try:
        mig._backfill_0010(c)
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
    n2 = c.execute("SELECT COUNT(*) FROM warehouse_stock").fetchone()[0]
    assert n1 == n2 == n_products, (n1, n2)
    c.isolation_level = ""
    c.close()
    ok("النقل: تغطية4/4 · هامش1e-6=0 · NULL→0 ·3.3333333333 Identical"
       " · SUM متطابق · products Identical · idempotent")

    # ===== S5 — فشل التحقق ⇒ ROLLBACK بلا جزئية =====
    c = sqlite3.connect(str(legacy))
    c.isolation_level = None
    snap = wh_rows(legacy)
    # تخريب داخل المعاملة: كمية خاطئة لمنتج91 (تتجاوز الهامش)
    c.execute("BEGIN")
    c.execute("UPDATE warehouse_stock SET qty=999 WHERE product_id=91")
    try:
        mig._backfill_0010(c)
    except mig.MigrationGateError as exc:
        assert "1e-6" in str(exc), str(exc)
        c.execute("ROLLBACK")
        print(f"   الفشل المتوقع: {str(exc)[:80]}…")
    else:
        c.execute("ROLLBACK")
        raise AssertionError("التخريب لم يُكتشف — فشل التحقق يجب أن يرفع")
    after = wh_rows(legacy)
    assert after == snap, "ROLLBACK لم يستعد الحالة — جزئية متبقية!"
    assert mismatch_count(c) == 0
    c.isolation_level = ""
    c.close()
    ok("فشل التحقق: استثناء صريح + ROLLBACK كامل (لا جزئية) ·"
       " الحالة Identical قبل/بعد")

    # ===== S6 — البوابة: يرفض بدون جاهزية (محاكاة عدم الوصل) =====
    c = sqlite3.connect(str(legacy))
    real_ready = mig._sync_ready
    mig._sync_ready = lambda: (False, "محاكاة اختبار: خطاف غير موصول")
    try:
        try:
            mig._fn_0010(c)
        except mig.MigrationDeferredError as exc:
            assert "مؤجَّل" in str(exc) and "sync_main_stock" in str(exc), str(exc)
            print(f"   البوابة: {str(exc)[:90]}…")
        else:
            raise AssertionError("_fn_0010 نفّذ بلا جاهزية المزامنة!")
    finally:
        mig._sync_ready = real_ready
    c.close()
    ok("_fn_0010: بدون جاهزية (محاكاة) → MigrationDeferredError بشرط"
       " الترتيب §7.1/§7.2 · البوابة تبقى فعّالة")

    # ===== S7 — المحرك: deferred + حفظ البيانات =====
    snap7 = wh_rows(legacy)
    rep7 = mig.run_migrations(legacy)
    assert rep7["applied"] == [] and rep7["deferred"] == []
    assert rep7["skipped"] == versions, rep7
    assert wh_rows(legacy) == snap7, "إعادة التشغيل لمس البيانات المنسوخة!"
    c = sqlite3.connect(str(legacy))
    applied7 = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    c.close()
    assert applied7 == versions
    ok("المحرك بعد التطبيق الكامل: skipped11 · بلا تسجيل جديد ·"
       " البيانات المنسوخة Identical")

    # ===== S8 — فشل محقَّن بعد0010 =====
    t_fail = mig.Migration(version="T_fail_after_0010",
                           sql="CREATE TABLE t10x (x);"
                               " SELECT * FROM no_such_t10;")
    fail_db = fresh_db("fail.db")
    try:
        mig.run_migrations(fail_db,
                           migrations=list(mig.MIGRATIONS) + [t_fail])
        raise AssertionError("الفشل لم يُرفع")
    except mig.MigrationError as e:
        assert "T_fail_after_0010" in str(e), str(e)
    c = sqlite3.connect(str(fail_db))
    applied = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err = c.execute("SELECT COUNT(*) FROM migration_errors"
                    " WHERE version='T_fail_after_0010'").fetchone()[0]
    gone = c.execute("SELECT COUNT(*) FROM sqlite_master"
                     " WHERE name='t10x'").fetchone()[0]
    c.close()
    assert applied == sorted(versions) and err == 1 and gone == 0
    ok("فشل محقَّن بعد0010:0000–0010 مطبَّقة · الفاشل وحده رُجع + مسجَّل")

    print("ALL OK")


if __name__ == "__main__":
    main()
