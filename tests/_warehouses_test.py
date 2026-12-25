# -*- coding: utf-8 -*-
"""المرحلة1 (Runtime Integration) — warehouses.py: المرآة الأساسية.

S1) استيراد نظيف: subprocess يستورد warehouses بلا database في sys.modules
    وبلا أي ملف جديد في APPDATA — ولا هذا الملف يستورد database إطلاقاً
S2) منتج جديد بلا صف MAIN → sync_main_stock ينشئ الصف (qty = products.stock)
    + updated_at ممتلئ + products.stock بلا أي تغيير
S3) صف MAIN قائم → التحديث يبدل qty ويحدّث updated_at
S4) products.stock = NULL → qty = 0 (سياسة COALESCE §6.2) ويبقى NULL في products
S5) تعدد المخازن: رصيد WH-02 لا يُمسّ مع sync لـMAIN
S6) reconcile: حالة متطابقة =0 · فرق مُحقَّن يُكتشف (qty_mismatch)
    · صف MAIN ناقص يُكتشف (missing_main_row) · فرق داخل الهامش1e-6 لا يُحسب
    · لا إصلاح تلقائي (القيم Identical قبل/بعد)
S7) ROLLBACK: (أ) إنشاء ثم رجع → الصف غائب (ب) تحديث ثم رجع → القديم في
    المرآتين (warehouse_stock و products) — ذرّية كاملة
S8) رفع الأخطاء بلا إخفاء: منتج مفقود · MAIN مفقود · رصيد سالب يخالف CHECK

عزل تام: APPDATA=tempfile · قواعد SQLite معزولة · لا Migration على قاعدة عميل ·
لا استيراد database (يُثبت في S1) · بلا تعديل main.py/erp_pages.py/database.py.
"""
import os
import sys
import sqlite3
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_wh_")))

import migrations as mig      # noqa: E402  (بعد sys.path — لبناء عيّنة معزولة)
import warehouses as wh       # noqa: E402  الوحدة تحت الاختبار

WORK = Path(tempfile.mkdtemp(prefix="wh_stage1_"))
print(f"   [عزل] APPDATA={os.environ['APPDATA']}")
print(f"   [عزل] WORK={WORK}")

STEP = ("0000_preflight_data", "0001_warehouses", "0002_warehouse_stock")


def ok(msg: str) -> None:
    print(f"OK: {msg}")


def fresh() -> Path:
    """قاعدة معزولة: منتجات قديمة معزولة + ترحيل0000–0002 فقط."""
    d = Path(tempfile.mkdtemp(prefix="wh_db_", dir=WORK))
    p = d / "t.db"
    conn = sqlite3.connect(str(p))
    conn.execute("""CREATE TABLE products (
        id INTEGER PRIMARY KEY, sku TEXT, barcode TEXT,
        name_ar TEXT NOT NULL, name_fr TEXT NOT NULL,
        category_id INTEGER, price REAL NOT NULL, cost REAL DEFAULT 0,
        stock INTEGER DEFAULT 0, unit TEXT DEFAULT 'قطعة',
        emoji TEXT DEFAULT '📦', active INTEGER DEFAULT 1, image TEXT)""")
    conn.commit()
    conn.close()
    items = [m for m in mig.MIGRATIONS if m.version in STEP]
    rep = mig.run_migrations(p, migrations=items)
    assert set(rep["applied"]) == set(STEP), f"تطبيق غير مكتمل: {rep}"
    assert rep["deferred"] == [], f"لا مؤجَّل متوقع: {rep}"
    return p


def conn_of(p: Path) -> sqlite3.Connection:
    """اتصال بتحكم يدوي كامل للمعاملة (نمط0006)."""
    c = sqlite3.connect(str(p))
    c.isolation_level = None
    return c


def add_product(c: sqlite3.Connection, name: str, stock) -> int:
    cur = c.execute(
        "INSERT INTO products (name_ar, name_fr, price, stock) VALUES (?,?,?,?)",
        (name, name, 10.0, stock))
    return int(cur.lastrowid)


def main_row(c: sqlite3.Connection, pid: int):
    return c.execute(
        "SELECT warehouse_id, qty, updated_at FROM warehouse_stock "
        "WHERE product_id=? AND warehouse_id=?",
        (pid, wh.get_main_id(c))).fetchone()


# ===== S1) استيراد نظيف بلا آثار جانبية =====
assert "database" not in sys.modules, "database دُخل ضمنياً في هذا الاختبار!"
sub_appdata = WORK / "sub_appdata"
sub_appdata.mkdir()
before = sorted(x.relative_to(sub_appdata) for x in sub_appdata.rglob("*"))
child = (
    "import sys, warehouses; "
    "assert 'database' not in sys.modules, 'database imported!'; "
    "assert not hasattr(warehouses, 'DB_PATH'), 'DB_PATH side effect'; "
    "assert callable(warehouses.sync_main_stock); "
    "assert callable(warehouses.reconcile_stock); "
    "assert callable(warehouses.get_main_id); "
    "print('clean')")
sub = subprocess.run(
    [sys.executable, "-c", child], cwd=str(ROOT),
    env={**os.environ, "APPDATA": str(sub_appdata),
         "PYTHONPATH": str(ROOT)},
    capture_output=True, text=True, timeout=120)
assert sub.returncode == 0, f"فشل الاستيراد:\n{sub.stdout}\n{sub.stderr}"
assert "clean" in sub.stdout, sub.stdout
after = sorted(x.relative_to(sub_appdata) for x in sub_appdata.rglob("*"))
assert before == after, f"الاستيراد أنشأ ملفات: {before} → {after}"
ok("S1) استيراد warehouses نظيف — بلا database · بلا DB_PATH · بلا ملفات جديدة")

# ===== S2) منتج جديد → إنشاء صف MAIN =====
p = fresh()
c = conn_of(p)
pid = add_product(c, "منتج جديد", 7)
wh.sync_main_stock(c, pid)
r = main_row(c, pid)
assert r is not None, "صف MAIN لم يُنشأ"
assert int(r[0]) == wh.get_main_id(c)
assert abs(float(r[1]) - 7.0) < 1e-9, r
assert r[2] and len(str(r[2])) == 19, f"updated_at غير ممتلئ: {r[2]!r}"
assert c.execute("SELECT stock FROM products WHERE id=?", (pid,)).fetchone()[0] == 7
ok("S2) منتج جديد: صف MAIN أُنشئ qty=7 · updated_at ممتلئ · products.stock لم يتغير")

# ===== S3) تحديث صف قائم =====
c.execute("UPDATE warehouse_stock SET qty=?, updated_at=? "
          "WHERE product_id=? AND warehouse_id=?",
          (5.0, "2000-01-01 00:00:00", pid, wh.get_main_id(c)))
c.execute("UPDATE products SET stock=? WHERE id=?", (9, pid))
wh.sync_main_stock(c, pid)
r = main_row(c, pid)
assert abs(float(r[1]) - 9.0) < 1e-9, f"qty قديم: {r}"
assert str(r[2]) != "2000-01-01 00:00:00", "updated_at لم يتحدّث"
ok("S3) صف قائم: qty5→9 · updated_at حُدّث")

# ===== S4) NULL ⇒ 0 حسب سياسة التصميم =====
pid_null = add_product(c, "رصيد NULL", None)
wh.sync_main_stock(c, pid_null)
r = main_row(c, pid_null)
assert abs(float(r[1]) - 0.0) < 1e-9, f"NULL لم يُعامل صفراً: {r}"
assert c.execute("SELECT stock FROM products WHERE id=?",
                 (pid_null,)).fetchone()[0] is None, "products.stock تغيّر!"
ok("S4) NULL: warehouse_stock.qty=0 · products.stock بقي NULL (COALESCE §6.2)")

# ===== S5) تعدد المخازن — رصيد WH-02 مقدَّس =====
c.execute("""INSERT INTO warehouses (code, name, is_default, active, address,
           created_at) VALUES ('WH-02', 'مخزن ثانٍ', 0, 1, '', '2020-01-01')""")
wh02 = int(c.execute("SELECT id FROM warehouses WHERE code='WH-02'"
                     ).fetchone()[0])
c.execute("""INSERT INTO warehouse_stock (warehouse_id, product_id, qty,
           updated_at) VALUES (?,?,?,?)""",
          (wh02, pid, 42.0, "2020-01-01 00:00:00"))
c.execute("UPDATE products SET stock=? WHERE id=?", (11, pid))
wh.sync_main_stock(c, pid)
q_wh02 = c.execute("SELECT qty FROM warehouse_stock WHERE warehouse_id=? "
                   "AND product_id=?", (wh02, pid)).fetchone()[0]
assert abs(float(q_wh02) - 42.0) < 1e-9, f"WH-02 مُسّ: {q_wh02}"
r = main_row(c, pid)
assert abs(float(r[1]) - 11.0) < 1e-9, f"MAIN لم يتحدث: {r}"
ok("S5) تعدد المخازن: WH-02=42 كما هو · MAIN حدّث إلى 11")

# ===== S6) reconcile_stock =====
# (أ) كل المنتجات مُزامَنة →0 فروقات
for row in c.execute("SELECT id FROM products").fetchall():
    wh.sync_main_stock(c, row[0])
n_prod = c.execute("SELECT COUNT(*) FROM products").fetchone()[0]
rep = wh.reconcile_stock(c)
assert rep["diff_count"] == 0 and rep["checked"] == n_prod, rep
assert rep["main_id"] == wh.get_main_id(c)
ok(f"S6a) حالة متطابقة: checked={rep['checked']} = عدد المنتجات · diff_count=0")

# (ب) فرق مُحقَّن (products.stock +3 بلا مرآة) → يُكتشف
c.execute("UPDATE products SET stock = stock + 3 WHERE id=?", (pid,))
before_p = c.execute("SELECT stock FROM products WHERE id=?",
                     (pid,)).fetchone()[0]
before_w = float(main_row(c, pid)[1])
rep = wh.reconcile_stock(c)
m = [d for d in rep["diffs"] if d["product_id"] == pid]
assert len(m) == 1 and m[0]["reason"] == "qty_mismatch", rep
assert abs(m[0]["delta"] - (before_w - float(before_p))) < 1e-9, m[0]
ok("S6b) فرق qty_mismatch يُكتشف بالقيمة والاتجاه")

# (ج) صف MAIN ناقص → missing_main_row
pid_new = add_product(c, "بلا مرآة", 4)
rep = wh.reconcile_stock(c)
m = [d for d in rep["diffs"] if d["product_id"] == pid_new]
assert len(m) == 1 and m[0]["reason"] == "missing_main_row", rep
ok("S6c) صف MAIN ناقص يُكتشف (missing_main_row)")

# (د) فرق داخل الهامش1e-6 لا يُحسب ( INTEGER يقبل الكسور — ديناميكية SQLite)
c.execute("UPDATE products SET stock = 5e-7 WHERE id=?", (pid_new,))
wh.sync_main_stock(c, pid_new)                      # صف الآن qty=5e-7
c.execute("UPDATE products SET stock = stock + 5e-7 WHERE id=?", (pid_new,))
rep = wh.reconcile_stock(c)
m = [d for d in rep["diffs"] if d["product_id"] == pid_new]
assert m == [], f"هامش1e-6 يجب ألا يُحسب: {m}"
ok("S6d) فرق5e-7 < هامش1e-6 → لا يُحسب فرقاً")

# (هـ) لا إصلاح تلقائي — القيم Identical قبل/بعد reconcile
snap_p = c.execute("SELECT id, stock FROM products ORDER BY id").fetchall()
snap_w = c.execute("SELECT warehouse_id, product_id, qty FROM warehouse_stock "
                   "ORDER BY warehouse_id, product_id").fetchall()
rep = wh.reconcile_stock(c)   # يعيد فروقاً (منها qty_mismatch المُحقَّن)
assert rep["diff_count"] >= 1, "لا فروق رغم الفرق المُحقَّن!"
snap_p2 = c.execute("SELECT id, stock FROM products ORDER BY id").fetchall()
snap_w2 = c.execute("SELECT warehouse_id, product_id, qty FROM warehouse_stock "
                    "ORDER BY warehouse_id, product_id").fetchall()
assert snap_p == snap_p2 and snap_w == snap_w2, "reconcile عدّل أرصدة!"
ok("S6e) reconcile كاشف فقط — صفر كتابة (Snapshots Identical)")

# ===== S7) ROLLBACK يُرجع UPSERT كاملاً =====
pid_rb = add_product(c, "منتج رجوع", 3)
c.execute("BEGIN")
wh.sync_main_stock(c, pid_rb)
assert main_row(c, pid_rb) is not None, "الصف يجب أن موجود داخل الـTx"
c.execute("ROLLBACK")
assert main_row(c, pid_rb) is None, "ROLLBACK لم يُرجع الإنشاء"
ok("S7a) إنشاء داخل Tx + ROLLBACK → الصف غائب")

qty_old = float(main_row(c, pid)[1])
stock_old = c.execute("SELECT stock FROM products WHERE id=?", (pid,)
                      ).fetchone()[0]
c.execute("BEGIN")
c.execute("UPDATE products SET stock=? WHERE id=?", (100, pid))
wh.sync_main_stock(c, pid)
assert abs(float(main_row(c, pid)[1]) - 100.0) < 1e-9, "داخل Tx: لم يتحدّث"
c.execute("ROLLBACK")
assert c.execute("SELECT stock FROM products WHERE id=?", (pid,)
                 ).fetchone()[0] == stock_old, "products لم يرجع"
assert abs(float(main_row(c, pid)[1]) - qty_old) < 1e-9, "warehouse_stock لم يرجع"
ok("S7b) تحديث داخل Tx + ROLLBACK → المرآتان عادتا للقديم (ذرّية)")

# ===== S8) رفع الأخطاء بلا إخفاء =====
try:
    wh.sync_main_stock(c, 999999999)
    raise AssertionError("منتج مفقود لم يرفع استثناء")
except ValueError as e:
    ok(f"S8a) منتج مفقود → ValueError: {e}")

pid_neg = add_product(c, "سالب", -5)
try:
    wh.sync_main_stock(c, pid_neg)
    raise AssertionError("CHECK(qty>=0) لم يرفع")
except sqlite3.IntegrityError as e:
    ok(f"S8b) رصيد سالب → IntegrityError من CHECK (لم يُخفَ): {e}")

p2 = fresh()
c2 = conn_of(p2)
c2.execute("DELETE FROM warehouses WHERE code='MAIN'")
try:
    wh.get_main_id(c2)
    raise AssertionError("MAIN مفقود لم يرفع")
except RuntimeError as e:
    ok(f"S8c) MAIN مفقود → RuntimeError: {e}")

c.close()
c2.close()
print("ALL OK")
