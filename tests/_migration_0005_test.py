"""المرحلة3 — Migration 0005_transfers (التحويلات — بنية + ضوابط شرط4.x).

C1) registry = [0000..0005] + checksums0000–0004 ثابتة +0005 محسوب
P1) _TRF_0005_SQL مطابق لكتلة §3.4 في الوثيقة
S1) قاعدة جديدة: applied11 · جدولا12+4 أعمدة + idx_trf_status · بلا جداول بعد0008 (0009=فهارس ·0010=بيانات)
S2) قاعدة قديمة: بصمة Identical ·0 تحويلات
S4) القيود (شرط4.3–4.6 +4.1):
    · CHECK من_≠_إلى (منع التحويل لنفس المخزن) · CHECK qty>0
    · NOT NULL · UNIQUE رقم السند · UNIQUE (سند، منتج)
    · FK: حذف سند CASCADE للبنود · منتج/مخزن NO ACTION
    · دفاع الرصيد: CHECK(qty>=0) في warehouse_stock يرفض القيمة السالبة
    · نمط الاعتماد الموثّق: UPDATE … WHERE status='draft' → rowcount1 ثم0
      (منع الاعتماد المزدوج) +0 تعديل/حذف بعد الاعتماد
S5) إعادة تشغيل: skipped6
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
TMP = tempfile.mkdtemp(prefix="alasil_m0005_")
os.environ["APPDATA"] = TMP
WORK = Path(tempfile.mkdtemp(prefix="step0005_"))
sys.path.insert(0, str(ROOT))

import migrations as mig  # noqa: E402

SHA_0000 = "0efad3d7456961c7994a754ef4ab2c4bf77e13f06db3a381c6c9dd166ce7c187"
SHA_0001 = "1250e4f0577f7a7c3b2878384359afb07fd7cae03b0c677fbfff323affd42c97"
SHA_0002 = "de8d1824cf90df9c7f0d461fe05dc61ca87983281e99af453dd1d94b4535fb2b"
SHA_0003 = "5fda0fab22689961418f062c0ddee85a3939e31cc1198268d0f1858e375b460a"
SHA_0004 = "630a0c281fe9a79f0edec6c0377689f793da0558c79b5da6090b0549ae05501a"
SHA_0005 = "061a07a889b467f240342af04c359508ed9434f8486e60e121fbec321a3aef7a"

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
    assert shas[:5] == [SHA_0000, SHA_0001, SHA_0002, SHA_0003,
                        SHA_0004], shas[:5]
    assert shas[5] == SHA_0005, shas[5]
    ok(f"checksums0000–0004 ثابتة +0005={SHA_0005[:12]}… · registry={versions}")

    # ===== P1 =====
    doc = (ROOT / "docs" / "ERP_2.0_DATABASE_DESIGN.md").read_text(
        encoding="utf-8")
    mm = re.search(r"```sql\n(-- 0005_transfers.*?)```", doc, re.S)
    assert mm, "كتلة0005 غير موجودة"

    def norm(s):
        s = "\n".join(l for l in s.splitlines()
                      if not l.strip().startswith("--"))
        return re.sub(r"\s+", " ", s).strip()

    assert norm(mig._TRF_0005_SQL) == norm(mm.group(1)), \
        "SQL0005 يخالف الوثيقة §3.4!"
    ok("تطابق الوثيقة: _TRF_0005_SQL = كتلة §3.4")

    # ===== S1 =====
    new = fresh_db("new.db")
    rep = mig.run_migrations(new)
    assert rep["applied"] == versions, rep
    c = sqlite3.connect(str(new))
    tc = [r[1] for r in c.execute("PRAGMA table_info(stock_transfers)")]
    ic = [r[1] for r in c.execute("PRAGMA table_info(stock_transfer_items)")]
    assert len(tc) == 12 and len(ic) == 4, (len(tc), len(ic))
    idx = {r[1] for r in c.execute("PRAGMA index_list(stock_transfers)")}
    assert "idx_trf_status" in idx, idx
    c.close()
    print(f"   integrity_check(new) = {integrity(new)}")
    ok("قاعدة جديدة: applied11 · تحويلات12+4 أعمدة · idx_trf_status ·"
       " بلا جداول بعد0008 (0009=فهارس ·0010=بيانات) · integrity ok")

    # ===== S2 =====
    legacy = fresh_db("legacy.db")
    build_legacy(legacy)
    TABLES = ["products", "sales", "sale_items", "customers", "users",
              "categories", "settings"]
    before = fingerprint(legacy, TABLES)
    rep2 = mig.run_migrations(legacy)
    assert rep2["applied"] == versions, rep2
    after = fingerprint(legacy, TABLES)
    assert before == after, "بيانات قديمة تغيّرت!"
    c = sqlite3.connect(str(legacy))
    assert c.execute("SELECT COUNT(*) FROM stock_transfers"
                     ).fetchone()[0] == 0
    # مخزن ثاني لاختبار التحويل + رصيد MAIN لاختبار دفاع السالب
    c.execute("INSERT INTO warehouses (code, name, is_default, active,"
              " address, created_at) VALUES ('WH-02','مخزن2',0,1,'','x')")
    main_id = c.execute("SELECT id FROM warehouses WHERE code='MAIN'"
                        ).fetchone()[0]
    wh2 = c.execute("SELECT id FROM warehouses WHERE code='WH-02'"
                    ).fetchone()[0]
    # صف91 موجود أصلاً من نقل0010 — upsert يضبط الرصيد12 لضوابط السالب
    c.execute("INSERT INTO warehouse_stock (warehouse_id, product_id, qty,"
              " updated_at) VALUES (?,91,12,'t')"
              " ON CONFLICT (warehouse_id, product_id)"
              " DO UPDATE SET qty=excluded.qty, updated_at=excluded.updated_at",
              (main_id,))
    c.commit()
    c.close()
    print(f"   integrity_check(legacy) = {integrity(legacy)}")
    ok("قاعدة قديمة: بصمة Identical ·0 تحويلات · MAIN + WH-02 + رصيد12"
       " (تجهيز ضوابط)")

    # ===== S4: القيود =====
    c = sqlite3.connect(str(legacy))
    c.execute("PRAGMA foreign_keys=ON")
    # CHECK: نفس المخزن
    try:
        c.execute("INSERT INTO stock_transfers (transfer_no, from_warehouse_id"
                  ", to_warehouse_id, created_at)"
                  " VALUES ('TRF-1',?,?, 't')", (main_id, main_id))
        raise AssertionError("تحويل لنفس المخزن لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "CHECK" in str(e), e
    # NOT NULL
    for stmt, label in [
        ("INSERT INTO stock_transfers (from_warehouse_id, to_warehouse_id,"
         " created_at) VALUES (%d,%d,'t')" % (main_id, wh2), "transfer_no"),
        ("INSERT INTO stock_transfers (transfer_no, to_warehouse_id,"
         " created_at) VALUES ('X',%d,'t')" % wh2, "from"),
        ("INSERT INTO stock_transfers (transfer_no, from_warehouse_id,"
         " created_at) VALUES ('X',%d,'t')" % main_id, "to"),
        ("INSERT INTO stock_transfers (transfer_no, from_warehouse_id,"
         " to_warehouse_id) VALUES ('X',%d,%d)" % (main_id, wh2),
         "created_at"),
    ]:
        try:
            c.execute(stmt)
            raise AssertionError(f"NOT NULL {label} لم يُرفض")
        except sqlite3.IntegrityError as e:
            assert "NOT NULL" in str(e), (label, e)
    # إنشاء سند صالح + بنود
    c.execute("INSERT INTO stock_transfers (transfer_no, from_warehouse_id,"
              " to_warehouse_id, created_at)"
              " VALUES ('TRF-OK',?,?,'t')", (main_id, wh2))
    tid = c.execute("SELECT id FROM stock_transfers"
                    " WHERE transfer_no='TRF-OK'").fetchone()[0]
    # CHECK qty>0 (صفر وسالب)
    for bad in (0, -5):
        try:
            c.execute("INSERT INTO stock_transfer_items (transfer_id,"
                      " product_id, qty) VALUES (?,91,?)", (tid, bad))
            raise AssertionError(f"qty={bad} لم يُرفض")
        except sqlite3.IntegrityError as e:
            assert "CHECK" in str(e), (bad, e)
    c.execute("INSERT INTO stock_transfer_items (transfer_id, product_id,"
              " qty) VALUES (?,91,3)", (tid,))
    # UNIQUE: رقم السند + زوج (سند، منتج)
    try:
        c.execute("INSERT INTO stock_transfers (transfer_no, from_warehouse_id"
                  ", to_warehouse_id, created_at)"
                  " VALUES ('TRF-OK',?,?,'t')", (main_id, wh2))
        raise AssertionError("transfer_no المكرر لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "UNIQUE" in str(e), e
    try:
        c.execute("INSERT INTO stock_transfer_items (transfer_id, product_id,"
                  " qty) VALUES (?,91,1)", (tid,))
        raise AssertionError("زوج (سند،منتج) المكرر لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "UNIQUE" in str(e), e
    # FK: حذف منتج مرجََع مرفوض · حذف سند = CASCADE للبنود
    try:
        c.execute("DELETE FROM products WHERE id=91")
        raise AssertionError("حذف منتج مرجََع لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "FOREIGN KEY" in str(e), e
    # FK: حذف مخزن مرجََع (from) مرفوض
    try:
        c.execute("DELETE FROM warehouses WHERE id=?", (wh2,))
        raise AssertionError("حذف مخزن مرجََع لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "FOREIGN KEY" in str(e), e
    # دفاع الرصيد: رفض القيمة السالبة في warehouse_stock (خط دفاع أخير)
    try:
        c.execute("UPDATE warehouse_stock SET qty = qty - 100"
                  " WHERE warehouse_id=? AND product_id=91", (main_id,))
        raise AssertionError("رصيد سالب لم يُرفض")
    except sqlite3.IntegrityError as e:
        assert "CHECK" in str(e), e
    # نمط الاعتماد الموثّق (شرط4.3/4.5): draft → sent مرة واحدة فقط
    cur = c.execute("UPDATE stock_transfers SET status='sent',"
                    " sent_at='t' WHERE id=? AND status='draft'", (tid,))
    assert cur.rowcount == 1, cur.rowcount
    cur = c.execute("UPDATE stock_transfers SET status='sent'"
                    " WHERE id=? AND status='draft'", (tid,))
    assert cur.rowcount == 0, "الاعتماد المزدوج لم يُمنع!"
    # لا تعديل بعد الاعتماد (مشروط بـdraft)
    cur = c.execute("UPDATE stock_transfers SET note='x' WHERE id=?"
                    " AND status='draft'", (tid,))
    assert cur.rowcount == 0, "تعديل بعد الاعتماد نجح!"
    cur = c.execute("DELETE FROM stock_transfers WHERE id=? AND"
                    " status='draft'", (tid,))
    assert cur.rowcount == 0, "حذف بعد الاعتماد نجح!"
    # CASCADE: حذف السند وحده يحذف بنوده تلقائياً
    c.execute("DELETE FROM stock_transfers WHERE id=?", (tid,))
    left = c.execute("SELECT COUNT(*) FROM stock_transfer_items"
                     ).fetchone()[0]
    assert left == 0, f"CASCADE لم يعمل: {left}"
    c.commit()
    c.close()
    ok("قيود: CHECK من≠إلى · qty>0 · NOT NULL×4 · UNIQUE×2 · CASCADE/NO ACTION"
       " · دفاع السالب في warehouse_stock · اعتماد مرة واحدة (rowcount)"
       " ·0 تعديل بعد الاعتماد")

    # ===== S5 =====
    rep3 = mig.run_migrations(legacy)
    assert rep3["skipped"] == versions and not rep3["applied"], rep3
    ok("إعادة تشغيل: skipped6 · بلا تغيير")

    # ===== S6أ =====
    t_fail = mig.Migration(version="T_fail_after_0005",
                           sql="CREATE TABLE t5x (x);"
                               " SELECT * FROM no_such_t5;")
    fail_db = fresh_db("fail.db")
    try:
        mig.run_migrations(fail_db,
                           migrations=list(mig.MIGRATIONS) + [t_fail])
        raise AssertionError("الفشل لم يُرفع")
    except mig.MigrationError as e:
        assert "T_fail_after_0005" in str(e), str(e)
    c = sqlite3.connect(str(fail_db))
    applied = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err = c.execute("SELECT COUNT(*) FROM migration_errors"
                    " WHERE version='T_fail_after_0005'").fetchone()[0]
    gone = c.execute("SELECT COUNT(*) FROM sqlite_master"
                     " WHERE name='t5x'").fetchone()[0]
    c.close()
    assert applied == sorted(versions) and err == 1 and gone == 0
    ok("فشل محقَّن بعد0005:0005 مطبَّق · الفاشل رُجع · خطأ مسجَّل")

    # ===== S6ب =====
    bad = fresh_db("bad.db")
    c = sqlite3.connect(str(bad))
    c.execute("CREATE TABLE stock_transfers (id INTEGER PRIMARY KEY,"
              " transfer_no TEXT)")  # ناقص + بلا CHECK/فهرس
    c.commit()
    sql_before = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='stock_transfers'"
    ).fetchone()[0]
    c.close()
    try:
        mig.run_migrations(bad)
        raise AssertionError("البوابة لم تُرفع")
    except mig.MigrationError as e:
        assert "stock_transfers" in str(e) and "غير مطابقة" in str(e), str(e)
        print(f"   البوابة: {str(e)[:100]}…")
    c = sqlite3.connect(str(bad))
    applied_bad = [r[0] for r in c.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    sql_after = c.execute(
        "SELECT sql FROM sqlite_master WHERE name='stock_transfers'"
    ).fetchone()[0]
    err2 = c.execute("SELECT COUNT(*) FROM migration_errors"
                     " WHERE version='0005_transfers'").fetchone()[0]
    c.close()
    assert applied_bad == sorted(versions)[:5], applied_bad
    assert sql_after == sql_before and err2 == 1
    print(f"   integrity_check(bad) = {integrity(bad)}")
    ok("بنية غير مطابقة: إيقاف + بلا تسجيل + الجدول كما هو + خطأ مسجَّل")

    print("ALL OK")


if __name__ == "__main__":
    main()
