"""اختبار محرك الترحيل — المرحلة3، الخطوة1 (المحرّك فقط، بلا جداول ERP).

تغطية (§6.5 + طلب المستخدم):
  A) تشغيل المحرك على «نسخة معزولة» من قاعدة قديمة فعلية (schema فعلي + بيانات)
     — الأصل لا يُلمس · بلا أي جدول ERP · البيانات بعدد نفسها · integrity ok
  B) منع التكرار + checksum + نسخة قبل الترحيل
  C) BEGIN IMMEDIATE (معاملة نشطة داخل الدالة · لا executescript)
  D) Rollback كامل عند الفشل + migration_errors باتصال مستقل (persisted)
  E) بوابة بيانات: توقف + عدم تسجيل
  F) سلامة WAL + استعادة النسخة الاحتياطية
  G) register(): منع تكرار الإصدار — السجل يبقى فارغاً\n  H) استكمال بعد إزالة السبب (السيناريو9 §7): توقف ثم تطبيق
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

    # ===== E2) استكمال بعد إزالة السبب (السيناريو9 من §7) =====
    cause = {"removed": False}

    def resume_fn(conn):
        if not cause["removed"]:
            raise mig.MigrationGateError("سبب مؤقت: منتج بلا مخزن MAIN")

    # (أ) السبب قائم → توقف + بلا تسجيل
    try:
        mig.run_migrations(work / "gate.db",
                           migrations=[mig.Migration("T1_resume",
                                                     fn=resume_fn)])
        raise AssertionError("لم يتوقف عند السبب المؤقت")
    except mig.MigrationError:
        pass
    assert "T1_resume" not in mig.applied_versions(work / "gate.db")
    # (ب) أُزيل السبب → إعادة التشغيل تستكمل وتسجّل
    cause["removed"] = True
    mig.run_migrations(work / "gate.db",
                       migrations=[mig.Migration("T1_resume", fn=resume_fn)])
    assert "T1_resume" in mig.applied_versions(work / "gate.db")
    ok("استكمال بعد إزالة السبب: توقف ثم تطبيق عند إعادة التشغيل")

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

    # ===== H) M-1: نسخة واحدة قبل أول حفظ فعلي · تأجيل بلا نسخة =====
    def _deferred_fn(conn):
        raise mig.MigrationDeferredError("مؤجَّل للاختبار")

    def fresh(name):
        d = work / name
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        return d / f"{name}.db"

    def backup_files(dbase):
        bdir = Path(dbase).parent / "backups"
        if not bdir.exists():
            return []
        return sorted(bdir.glob("pre_migration_*.db"))

    # H1) جميع الترحيلات المتبقية مؤجَّلة: صفر نسخة جديدة
    h1 = fresh("h1")
    r_h1 = mig.run_migrations(
        h1, migrations=[mig.Migration("H_defer_a", fn=_deferred_fn),
                        mig.Migration("H_defer_b", fn=_deferred_fn)])
    assert r_h1["applied"] == [] and not r_h1["skipped"], r_h1
    assert r_h1["deferred"] == ["H_defer_a", "H_defer_b"], r_h1
    assert r_h1["backup"] is None, r_h1
    assert backup_files(h1) == [], [p.name for p in backup_files(h1)]
    assert mig.applied_versions(h1) == {}
    ok("H1) كل المتبق مؤجَّل: صفر Backup · deferred×2 ·0 تسجيل")

    # H2) ترحيل قابل للتنفيذ: Backup قبل التنفيذ — محتواها ما قبل التغيير
    h2 = fresh("h2")
    r_h2 = mig.run_migrations(
        h2, migrations=[mig.Migration("H_ok", sql="CREATE TABLE h2_t (x);")])
    assert r_h2["applied"] == ["H_ok"] and r_h2["backup"], r_h2
    assert len(backup_files(h2)) == 1, [p.name for p in backup_files(h2)]
    bk = sqlite3.connect(str(r_h2["backup"]))
    assert bk.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name='h2_t'"
    ).fetchone()[0] == 0, "النسخة يجب أن تسبق التغيير!"
    bk.close()
    cc = sqlite3.connect(str(h2))
    assert cc.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name='h2_t'"
    ).fetchone()[0] == 1, "التطبيق الفعلي مفقود"
    cc.close()
    ok("H2) تنفيذ فعلي: Backup1 قبل الحفظ (محتواها ما قبل التغيير) · مطبَّق بعدها")

    # H3) ترحيل قابل يتبعه مؤجَّل: Backup واحد فقط
    h3 = fresh("h3")
    r_h3 = mig.run_migrations(
        h3, migrations=[mig.Migration("H_ok3", sql="CREATE TABLE h3_t (x);"),
                        mig.Migration("H_defer3", fn=_deferred_fn)])
    assert r_h3["applied"] == ["H_ok3"], r_h3
    assert r_h3["deferred"] == ["H_defer3"], r_h3
    assert r_h3["backup"] is not None
    assert len(backup_files(h3)) == 1, [p.name for p in backup_files(h3)]
    ok("H3) قابل يتبعه مؤجَّل: Backup واحد بالضبط (بلا تكرار)")

    # H4) فشل ترحيل بعد Backup: الناجح محفوظ · الفاشل رُجع · خطأ مسجَّل
    h4 = fresh("h4")
    try:
        mig.run_migrations(
            h4, migrations=[mig.Migration("H_ok4", sql="CREATE TABLE h4_t (x);"),
                            mig.Migration("H_bad4",
                                          sql="SELECT * FROM no_such_h4;")])
        raise AssertionError("الفشل لم يُرفع")
    except mig.MigrationError as e:
        assert "H_bad4" in str(e), str(e)
    cc = sqlite3.connect(str(h4))
    applied_h4 = [r[0] for r in cc.execute(
        "SELECT version FROM schema_migrations ORDER BY version")]
    err_h4 = cc.execute("SELECT COUNT(*) FROM migration_errors"
                        " WHERE version='H_bad4'").fetchone()[0]
    t4 = cc.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='h4_t'"
                    ).fetchone()[0]
    gone_h4 = cc.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE name='no_such_h4'"
    ).fetchone()[0]
    cc.close()
    assert applied_h4 == ["H_ok4"], applied_h4
    assert err_h4 == 1 and t4 == 1 and gone_h4 == 0
    assert len(backup_files(h4)) == 1, [p.name for p in backup_files(h4)]
    ok("H4) فشل بعد Backup: الناجح مطبَّق · الفاشل رُجع · خطأ مسجَّل · Backup1")

    # H5) إعادة التشغيل بعد التأجيل: لا تراكم Backup جديد
    h5 = fresh("h5")
    only_deferred = [mig.Migration("H_defer5", fn=_deferred_fn)]
    r1 = mig.run_migrations(h5, migrations=only_deferred)
    n1 = len(backup_files(h5))
    r2 = mig.run_migrations(h5, migrations=only_deferred)
    n2 = len(backup_files(h5))
    assert r1["backup"] is None and r2["backup"] is None, (r1, r2)
    assert r1["deferred"] == r2["deferred"] == ["H_defer5"]
    assert n1 == n2 == 0, (n1, n2)
    ok("H5) إعادة تشغيل بعد التأجيل:0 نسخة في المرتين · صفر تراكم (M-1)")

    print("ALL OK")


if __name__ == "__main__":
    main()
