"""اختبار محرك الترحيل — المرحلة3، الخطوة1 (المحرّك فقط، بلا جداول ERP).

تغطية (§6.5 + طلب المستخدم):
  A) تشغيل المحرك على «نسخة معزولة» من قاعدة قديمة فعلية (schema فعلي + بيانات)
     — الأصل لا يُلمس · بلا أي جدول ERP · البيانات بعدد نفسها · integrity ok
  B) منع التكرار + checksum + نسخة قبل الترحيل
  C) BEGIN IMMEDIATE (معاملة نشطة داخل الدالة · لا executescript)
  D) Rollback كامل عند الفشل + migration_errors باتصال مستقل (persisted)
  E) بوابة بيانات: توقف + عدم تسجيل
  F) سلامة WAL + استعادة النسخة الاحتياطية
  G) register(): منع تكرار الإصدار — السجل يبقى فارغاً
"""
import os
import sys
import shutil
import sqlite3
import tempfile
import inspect
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# عزل تام: قاعدة مؤقتة — لا تُلمس قاعدة العميل إطلاقاً
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_mig_")))

import database as db      # لبناء «قاعدة قديمة فعلية» فقط — لا تعديل عليه
import migrations as mig   # المحرك المُختبَر


def ok(msg):
    print(f"OK: {msg}")


def counts(path):
    c = sqlite3.connect(str(path))
    try:
        names = ("products", "sales", "sale_items", "customers", "users",
                 "settings", "stock_moves", "categories")
        return {n: c.execute(f"SELECT COUNT(*) FROM {n}").fetchone()[0] for n in names}
    finally:
        c.close()


def main():
    work = Path(tempfile.mkdtemp(prefix="mig_work_"))

    # ===== A) نسخة معزولة من قاعدة قديمة فعلية =====
    db.init_db()
    legacy = Path(db.DB_PATH)                       # داخل APPDATA المؤقت فقط
    old_copy = work / "old_copy.db"
    src = sqlite3.connect(str(legacy))
    dst = sqlite3.connect(str(old_copy))
    src.backup(dst)                                 # استنساخ آمن (WAL-safe)
    dst.close()
    src.close()
    before = counts(old_copy)
    assert any(v > 0 for v in before.values()), f"قاعدة قديمة بلا بيانات: {before}"

    rep = mig.run_migrations(old_copy, migrations=[])   # سجل فارغ — بلا ERP
    assert rep["applied"] == [] and rep["backup"] is None, rep
    after = counts(old_copy)
    assert before == after, f"البيانات تغيّرت: {before} -> {after}"
    ok(f"محرك على نسخة قديمة معزولة — البيانات بعدد نفسها: {after}")

    ok_m, msg_m = mig.integrity_ok(old_copy)
    assert ok_m, msg_m
    print(f"   integrity_check(old_copy) = {msg_m}")
    assert mig.applied_versions(old_copy) == {}
    # لا جدول ERP أُنشئ
    c = sqlite3.connect(str(old_copy))
    erp = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name IN "
                    "('warehouses','warehouse_stock','audit_log','stock_transfers')").fetchone()[0]
    c.close()
    assert erp == 0, f"جداول ERP أُنشئت رغم المنع! {erp}"
    ok("جداول التحكم فقط (schema_migrations فارغ) — صفر جدول ERP")

    # ===== B) منع التكرار + checksum + نسخة قبل الترحيل =====
    db1 = work / "synth.db"
    t1 = mig.Migration("T1_scratch", sql="""
        CREATE TABLE scratch_t (id INTEGER PRIMARY KEY, note TEXT);
        INSERT INTO scratch_t (note) VALUES ('a');
    """)
    t2 = mig.Migration("T2_rows", sql="""
        INSERT INTO scratch_t (note) VALUES ('b');
        INSERT INTO scratch_t (note) VALUES ('c');
    """)
    r1 = mig.run_migrations(db1, migrations=[t1, t2])
    assert r1["applied"] == ["T1_scratch", "T2_rows"], r1
    assert r1["backup"], "لا نسخة احتياطية!"
    b1 = sqlite3.connect(str(r1["backup"]))
    has_before = b1.execute("SELECT COUNT(*) FROM sqlite_master "
                            "WHERE name='scratch_t'").fetchone()[0]
    b1.close()
    assert has_before == 0, "النسخة الاحتياطية يجب أن تسبق الترحيل"
    ok_b, msg_b = mig.integrity_ok(r1["backup"])
    assert ok_b, msg_b
    print(f"   integrity_check(backup) = {msg_b}")
    ok(f"تطبيق أولي + نسخة قبل الترحيل ({Path(r1['backup']).name})")

    r2 = mig.run_migrations(db1, migrations=[t1, t2])
    assert r2["applied"] == [] and r2["skipped"] == ["T1_scratch", "T2_rows"], r2
    c = sqlite3.connect(str(db1))
    n = c.execute("SELECT COUNT(*) FROM scratch_t").fetchone()[0]
    c.close()
    assert n == 3, f"تكرار! {n}"
    ok(f"منع التكرار: تشغيل ثانٍ تخطّى كلا الترحيلين (scratch_t={n} فقط)")

    try:
        mig.run_migrations(db1, migrations=[mig.Migration("T1_scratch", sql="CREATE TABLE evil (x);")])
        raise AssertionError("checksum معدَّل لم يُرفض")
    except mig.ChecksumMismatch:
        pass
    ok("checksum: تغيير نص ترحيل مطبَّق -> رفض صريح (ChecksumMismatch)")

    # ===== C) BEGIN IMMEDIATE =====
    assert mig.BEGIN_SQL == "BEGIN IMMEDIATE"
    src_engine = inspect.getsource(mig.run_migrations)
    assert "BEGIN_SQL" in src_engine and "executescript" not in src_engine
    seen = {}
    tfn = mig.Migration("T3_txcheck", fn=lambda conn: seen.update(in_tx=conn.in_transaction))
    r3 = mig.run_migrations(work / "tx.db", migrations=[tfn])
    assert seen.get("in_tx") is True, seen
    assert r3["applied"] == ["T3_txcheck"]
    ok("BEGIN IMMEDIATE: الدالة داخل معاملة نشطة (in_transaction=True) + بلا executescript")

    # ===== D) Rollback + تسجيل باتصال مستقل =====
    db2 = work / "fail.db"
    mig.run_migrations(db2, migrations=[t1])
    t_bad = mig.Migration("T4_bad", sql="""
        CREATE TABLE scratch_r (x INTEGER);
        INSERT INTO no_such_table_xyz VALUES (1);
    """)
    t_later = mig.Migration("T5_later", sql="CREATE TABLE later_t (x INTEGER);")
    try:
        mig.run_migrations(db2, migrations=[t1, t_bad, t_later])
        raise AssertionError("الترحيل الفاشل لم يوقف التنفيذ")
    except mig.MigrationError as e:
        print(f"   متوقع ومسجَّل: {e}")
    c = sqlite3.connect(str(db2))
    has_r = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='scratch_r'").fetchone()[0]
    has_later = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='later_t'").fetchone()[0]
    c.close()
    assert has_r == 0, "ROLLBACK فشل — scratch_r متبقية"
    assert has_later == 0, "T5 طُبّق رغم الفشل (شرط5.10: توقف فوري)"
    errs = sqlite3.connect(str(db2))
    rows = errs.execute("SELECT version, error FROM migration_errors ORDER BY id").fetchall()
    errs.close()
    assert any(r[0] == "T4_bad" for r in rows), rows
    # دليل «اتصال مستقل»: السطر نجى بعد ROLLBACK (لو كان داخل Tx لاختفى)
    ok(f"ROLLBACK كامل (scratch_r=0 · later_t=0) + migration_errors باتصال مستقل: "
       f"{rows[-1][0]} — {rows[-1][1][:60]}")
    ok_f, msg_f = mig.integrity_ok(db2)
    assert ok_f, msg_f
    print(f"   integrity_check(after failure) = {msg_f}")
    assert "T1_scratch" in mig.applied_versions(db2)
    ok("القاعدة سليمة بعد الفشل + الترحيلات السابقة محفوظة")

    # ===== E) بوابة بيانات =====
    def gate_fn(conn):
        raise mig.MigrationGateError("بيانات غير متوافقة: منتج برصيد سالب")
    try:
        mig.run_migrations(work / "gate.db",
                           migrations=[mig.Migration("T0_gate", fn=gate_fn)])
        raise AssertionError("البوابة لم توقف")
    except mig.MigrationError as e:
        assert "غير متوافقة" in str(e)
    assert "T0_gate" not in mig.applied_versions(work / "gate.db")
    ok("بوابة البيانات: توقف + عدم التسجيل + سطر خطأ في migration_errors")

    # ===== F) WAL + استعادة النسخة الاحتياطية =====
    c = sqlite3.connect(str(db1))
    jm = c.execute("PRAGMA journal_mode").fetchone()[0]
    c.close()
    assert jm == "wal", jm
    ok(f"WAL: وضع الدفتر بعد الترحيل = {jm}")
    restored = work / "restored.db"
    shutil.copy(r1["backup"], restored)
    for sfx in ("-wal", "-shm"):
        p = Path(str(restored) + sfx)
        if p.exists():
            p.unlink()
    c = sqlite3.connect(str(restored))
    has = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='scratch_t'").fetchone()[0]
    c.close()
    assert has == 0, "الاستعادة لم تُرجع الحالة القديمة"
    r_restore = mig.run_migrations(restored, migrations=[t1, t2])
    assert r_restore["applied"] == ["T1_scratch", "T2_rows"], r_restore
    ok_r, msg_r = mig.integrity_ok(restored)
    assert ok_r, msg_r
    print(f"   integrity_check(restored) = {msg_r}")
    ok("استعادة النسخة: الحالة القديمة رُدّت + إعادة ترحيل نظيفة")

    # ===== G) register() =====
    mreg = mig.Migration("T_reg", sql="CREATE TABLE reg_t (x);")
    mig.register(mreg)
    try:
        mig.register(mig.Migration("T_reg", sql="CREATE TABLE reg2 (x);"))
        raise AssertionError("تكرار السجل لم يُمنع")
    except ValueError:
        pass
    mig.MIGRATIONS.remove(mreg)
    versions = [m.version for m in mig.MIGRATIONS]
    assert versions == ["0000_preflight_data", "0001_warehouses",
                        "0002_warehouse_stock",
                        "0003_audit_log", "0004_inventory",
                        "0005_transfers", "0006_purchase_orders",
 "0007_loyalty_promotions",
 "0008_branches_sync_devices",
 "0009_indexes_legacy",
 "0010_warehouse_backfill"], versions
    ok(f"register(): منع تكرار الإصدار + السجل = المعتمد فقط {versions}")

    print("ALL OK")


if __name__ == "__main__":
    main()
