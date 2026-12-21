"""المرحلة3 — Migration 0007_loyalty_promotions (الولاء والعروض).

C1) registry = [0000..0007] + checksums0000–0006 ثابتة +0007 محسوب
P1) _LOY_0007_SQL مطابق لكتلة §3.6 في الوثيقة
S1) قاعدة جديدة: applied8 ·5جداول (7+13+4+16+5) ·3فهارس · بلا مزامنة فعلية
S2) قاعدة قديمة فيها فواتير: بصمة الفواتير/البنود Identical قبل/بعد ·
    جداول الولاء فارغة (لا تأثير على الفواتير القديمة)
S4) القيود: CHECK kind/scope/value/BETWEEN · UNIQUE code/name · NOT NULL ·
    FK: عميل/فاتورة/فئة NO ACTION · خصم الفاتورة CASCADE (D11) ·
    delta سالب مسموح (استبدال)
S5) الفواتير القديمة: حذف فاتورة قديمة بلا خصومات يعمل بلا أيتام ·
    فاتورة بخصومات: حذفها CASCADE لسطورها (0 أيتام)
S6) إعادة تشغيل: skipped8 · Rollback فشل + بوابة بنية

عزل تام: APPDATA=tempfile — لا قاعدة عميل إطلاقاً.
"""
import os
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.mkdtemp(prefix="alasil_m0007_")
os.environ["APPDATA"] = TMP
WORK = Path(tempfile.mkdtemp(prefix="step0007_"))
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
    """قاعدة قديمة فيها فواتير فعلية (منتجات + مبيعات + عميل)."""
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
    for i in (91, 92, 93):
        c.execute(
            "INSERT INTO sales (id, invoice_no, created_at, user_id,"
            " subtotal, discount, tax, total, paid, change_due,"
            " payment_method) VALUES (?,?,'2026-01-0510:00:00',7,10.5,0,0,"
            "10.5,20,9.5,'cash')", (i, f"INV-{i}"))
        c.execute("INSERT INTO sale_items (sale_id, product_id, name, qty,"
                  " price) VALUES (?,91,'منتج91',1,10.5)", (i,))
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
    assert shas[:7] == [SHA_0000, SHA_0001, SHA_0002, SHA_0003, SHA_0004,
                        SHA_0005, SHA_0006], shas[:7]
    assert shas[7] == SHA_0007, shas[7]
    ok(f"checksums0000–0006 ثابتة +0007={SHA_0007[:12]}… · registry={versions}")

    # ===== P1 =====
    doc = (ROOT / "docs" / "ERP_2.0_DATABASE_DESIGN.md").read_text(
        encoding="utf-8")
    mm = re.search(r"```sql\n(-- 0007_loyalty_promotions.*?)```", doc, re.S)
    assert mm, "كتلة0007 غير موجودة"

    def norm(s):
        s = "\n".join(l for l in s.splitlines()
                      if not l.strip().startswith("--"))
        return re.sub(r"\s+", " ", s).strip()

    assert norm(mig._LOY_0007_SQL) == norm(mm.group(1)), \
        "SQL0007 يخالف الوثيقة §3.6!"
    ok("تطابق الوثيقة: _LOY_0007_SQL = كتلة §3.6")

    # ===== S1 =====
    new = fresh_db("new.db")
    rep = mig.run_migrations(new)
    assert rep["applied"] == versions[:10], rep
    c = sqlite3.connect(str(new))
    for t, n in (("loyalty_points", 7), ("coupons", 13), ("customer_tiers", 4),
                 ("promotions", 16), ("sale_discount_lines", 5)):
        cols = [r[1] for r in c.execute(f"PRAGMA table_info({t})")]
        assert len(cols) == n, (t, len(cols))
    for tbl, want in (("loyalty_points", "idx_points_customer"),
                      ("coupons", "idx_coupons_active"),
                      ("sale_discount_lines", "idx_disc_sale")):
        have = {r[1] for r in c.execute(f"PRAGMA index_list({tbl})")}
        assert want in have, (tbl, have)
    c.close()
    print(f"   integrity_check(new) = {integrity(new)}")
    ok("قاعدة جديدة: applied8 ·5جداول7+13+4+16+5 ·3فهارس · بلا مزامنة فعلية"
       " · integrity ok")

    # ===== S2: الفواتير القديمة لا تتأثر =====
    legacy = fresh_db("legacy.db")
    build_legacy(legacy)
    TABLES = ["sales", "sale_items", "products", "customers", "users",
              "categories", "settings"]
    before = fingerprint(legacy, TABLES)
    rep2 = mig.run_migrations(legacy)
    assert rep2["applied"] == versions[:10], rep2
    after = fingerprint(legacy, TABLES)
    assert before == after, "الفواتير القديمة تغيّرت!"
    c = sqlite3.connect(str(legacy))
    for t in ("loyalty_points", "coupons", "promotions",
              "sale_discount_lines"):
        assert c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0, t
    c.close()
    print(f"   integrity_check(legacy) = {integrity(legacy)}")
    ok("قاعدة قديمة بفواتير: بصمة Identical · جداول الولاء فارغة (0 تأثير)"
       " · integrity ok")

    # ===== S4: القيود =====
    c = sqlite3.connect(str(legacy))
    c.execute("PRAGMA foreign_keys=ON")
    # NOT NULL + CHECK kinds
    for stmt, label in [
        ("INSERT INTO loyalty_points (delta, kind, created_at)"
         " VALUES (1,'earn','t')", "customer_id"),
        ("INSERT INTO loyalty_points (customer_id, kind, created_at)"
         " VALUES (91,'earn','t')", "delta"),
        ("INSERT INTO loyalty_points (customer_id, delta, created_at)"
         " VALUES (91,1,'t')", "kind"),
        ("INSERT INTO coupons (kind, value, created_at)"
         " VALUES ('percent',10,'t')", "code"),
        ("INSERT INTO customer_tiers (name, min_spent) VALUES ('T1',100)",
         None),
    ]:
        if label is None:
            continue
        try:
            c.execute(stmt)
            raise AssertionError(f"NOT NULL {label} لم يُرفض")
        except sqlite3.IntegrityError as e:
            assert "NOT NULL" in str(e), (label, e)
    # CHECK: kind IN (نقاط + كوبونات + عروض) · scope · value · BETWEEN
    for stmt, frag in [
        ("INSERT INTO loyalty_points (customer_id, delta, kind, created_at)"
         " VALUES (91,1,'bad','t')", "CHECK"),
        ("INSERT INTO coupons (code, kind, value, created_at)"
         " VALUES ('K2','bogus',10,'t')", "CHECK"),
        ("INSERT INTO coupons (code, kind, value, created_at)"
         " VALUES ('K3','fixed',0,'t')", "CHECK"),
        ("INSERT INTO customer_tiers (name, min_spent, discount_percent)"
         " VALUES ('T2',0,101)", "CHECK"),
        ("INSERT INTO customer_tiers (name, min_spent, discount_percent)"
         " VALUES ('T3',0,-1)", "CHECK"),
        ("INSERT INTO promotions (name, kind, created_at)"
         " VALUES ('P','bogus','t')", "CHECK"),
        ("INSERT INTO promotions (name, kind, scope, created_at)"
         " VALUES ('P2','percent','bad','t')", "CHECK"),
    ]:
        try:
            c.execute(stmt)
            raise AssertionError(f"لم يُرفض: {stmt[:60]}")
        except sqlite3.IntegrityError as e:
            assert frag in str(e), (stmt[:50], e)
    # قيم صحيحة مقبولة: delta سالب (استبدال) · scope both · خصم100
    c.execute("INSERT INTO loyalty_points (customer_id, delta, kind,"
              " created_at) VALUES (91,-50,'redeem','t')")
    # نقاط مربوطة بفاتورة93 (لاختبار NO ACTION على sale_id)
    c.execute("INSERT INTO loyalty_points (customer_id, sale_id, delta, kind,"
              " created_at) VALUES (91,93,10,'earn','t')")
    c.execute("INSERT INTO customer_tiers (name, min_spent, discount_percent)"
              " VALUES ('ذهبية',1000,100)")
    c.execute("INSERT INTO promotions (name, kind, scope, created_at)"
              " VALUES ('عرض','percent','both','t')")
    c.execute("INSERT INTO coupons (code, kind, value, created_at)"
              " VALUES ('K0','percent',10,'t')")
    # UNIQUE: code + name
    for stmt in ("INSERT INTO coupons (code, kind, value, created_at)"
                 " VALUES ('K0','fixed',5,'t')",
                 "INSERT INTO customer_tiers (name, min_spent)"
                 " VALUES ('ذهبية',500)"):
        try:
            c.execute(stmt)
            raise AssertionError("UNIQUE لم يُرفض")
        except sqlite3.IntegrityError as e:
            assert "UNIQUE" in str(e), e
    # افتراضيات الكوبون
    c.execute("INSERT INTO coupons (code, kind, value, created_at)"
              " VALUES ('K5','percent',10,'t')")
    row = c.execute("SELECT min_total, max_uses, used_count, active"
                    " FROM coupons WHERE code='K5'").fetchone()
    assert row == (0, 0, 0, 1), row
    # FK: حذف عميل له نقاط مرفوض · حذف فاتورة لها نقاط مرفوض (NO ACTION)
    try:
        c.execute("DELETE FROM customers WHERE id=91")
        raise AssertionError("حذف عميل له نقاط لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "FOREIGN KEY" in str(e), e
    try:
        c.execute("DELETE FROM sales WHERE id=93")
        raise AssertionError("حذف فاتورة لها نقاط لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "FOREIGN KEY" in str(e), e
    # D11: فاتورة بخصومات → حذفها CASCADE لسطورها
    c.execute("INSERT INTO sale_discount_lines (sale_id, promotion_id, label,"
              " amount) VALUES (92,NULL,'عرض%',5)")
    c.execute("DELETE FROM sales WHERE id=92")
    orphan = c.execute("SELECT COUNT(*) FROM sale_discount_lines WHERE"
                       " sale_id=92").fetchone()[0]
    items_left = c.execute("SELECT COUNT(*) FROM sale_items WHERE sale_id=92"
                           ).fetchone()[0]
    assert orphan == 0 and items_left == 0, (orphan, items_left)
    c.commit()
    c.close()
    print(f"   integrity_check(legacy بعد) = {integrity(legacy)}")
    ok("قيود: CHECK×7 (kind/scope/value/BETWEEN) · UNIQUE×2 · NOT NULL ·"
       " افتراضيات · delta سالب · NO ACTION عميل/فاتورة · CASCADE خصومات D11"
       " بلا أيتام")

    # ===== S5: الفاتورة القديمة91 (بلا خصومات) تُحذف كعادتها =====
    c = sqlite3.connect(str(legacy))
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("DELETE FROM sales WHERE id=91")  # بلا سطور خصومات → بلا أيتام
    left91 = c.execute("SELECT COUNT(*) FROM sale_discount_lines WHERE"
                       " sale_id=91").fetchone()[0]
    assert left91 == 0
    c.commit()
    c.close()
    ok("فاتورة قديمة بلا خصومات: حذفها كعادتها ·0 أيتام ·0 تغيير سلوك")

    # ===== S6أ =====
    rep3 = mig.run_migrations(legacy)
    assert rep3["skipped"] == versions[:10] and not rep3["applied"], rep3
    t_fail = mig.Migration(version="T_fail_after_0007",
                           sql="CREATE TABLE t7x (x);"
                               " SELECT * FROM no_such_t7;")
    fail_db = fresh_db("fail.db")
    try:
        mig.run_migrations(fail_db,
                           migrations=list(mig.MIGRATIONS) + [t_fail])
        raise AssertionError("الفشل لم يُرفع")
    except mig.MigrationError as e:
        assert "T_fail_after_0007" in str(e), str(e)
    c = sqlite3.connect(str(fail_db))
    applied = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err = c.execute("SELECT COUNT(*) FROM migration_errors"
                    " WHERE version='T_fail_after_0007'").fetchone()[0]
    gone = c.execute("SELECT COUNT(*) FROM sqlite_master"
                     " WHERE name='t7x'").fetchone()[0]
    c.close()
    assert applied == sorted(versions)[:10] and err == 1 and gone == 0
    ok("إعادة تشغيل skipped8 · فشل محقَّن بعد0007: رُجع + خطأ مسجَّل")

    # ===== S6ب =====
    bad = fresh_db("bad.db")
    c = sqlite3.connect(str(bad))
    c.execute("CREATE TABLE coupons (id INTEGER PRIMARY KEY, code TEXT)")
    c.commit()
    sql_before = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='coupons'"
    ).fetchone()[0]
    c.close()
    try:
        mig.run_migrations(bad)
        raise AssertionError("البوابة لم تُرفع")
    except mig.MigrationError as e:
        assert "coupons" in str(e) and "غير مطابقة" in str(e), str(e)
        print(f"   البوابة: {str(e)[:100]}…")
    c = sqlite3.connect(str(bad))
    applied_bad = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    sql_after = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='coupons'"
    ).fetchone()[0]
    err2 = c.execute("SELECT COUNT(*) FROM migration_errors"
                     " WHERE version='0007_loyalty_promotions'").fetchone()[0]
    c.close()
    assert applied_bad == sorted(versions)[:7], applied_bad
    assert sql_after == sql_before and err2 == 1
    print(f"   integrity_check(bad) = {integrity(bad)}")
    ok("بنية غير مطابقة: إيقاف + بلا تسجيل + الجدول كما هو + خطأ مسجَّل")

    print("ALL OK")


if __name__ == "__main__":
    main()
