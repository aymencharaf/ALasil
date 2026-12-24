"""محرّك الترحيل الآمن لقاعدة بيانات ALASIL POS — المرحلة3، الخطوة1 (المحرّك فقط).

التصميم المرجعي: docs/ERP_2.0_DATABASE_DESIGN.md §6.
ما ينفَّذه هذا الملف الآن:
  · Migration Registry + سجلّي التحكم: schema_migrations / migration_errors
  · checksum (sha256) لكل ترحيل + رفض إعادة تنفيذ ترحيل مطبَّق معدَّل
  · منع التكرار (الإصدارات المسجَّلة تُتخطى)
  · BEGIN IMMEDIATE لكل ترحيل + تنفيذ الجمل جملة-جملة (لا executescript — G1)
  · نسخة احتياطية عبر SQLite Backup API + integrity_check قبل أول ترحيل
    يُحفظ فعلياً (نسخة واحدة لكل دورة — ترحيل مؤجَّل بلا نسخة: M-1)
  · ROLLBACK عند الفشل + تسجيل الخطأ باتصال مستقل بعد التراجع (شرط5.9)

ممنوع في هذه الخطوة (بموافقة المستخدم):
  · جداول ERP فعلية (السجل فارغ — تُضاف في الخطوات اللاحقة وحدها)
  · تشغيل على قاعدة العميل الأصلية أو الإنتاج
  · تعديل database.py / main.py

لا يستدعي هذا الملف أي شيء من database.py — مستقل تماماً (stdlib فقط).
"""
from __future__ import annotations

import hashlib
import inspect
import sqlite3
import time
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Sequence

# قفل الكتابة الفوري (شرط5.5) — ثابت للاختبار والمراجعة
BEGIN_SQL = "BEGIN IMMEDIATE"

# جداول التحكم — تُنشأ باتصال مستقل بوضع autocommit وخارج أي معاملة ترحيل
_CONTROL_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS schema_migrations ("
    " version TEXT PRIMARY KEY,"
    " applied_at TEXT NOT NULL,"
    " checksum TEXT NOT NULL,"
    " duration_ms INTEGER NOT NULL DEFAULT 0)"
)
_ERRORS_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS migration_errors ("
    " id INTEGER PRIMARY KEY,"
    " version TEXT NOT NULL,"
    " failed_at TEXT NOT NULL,"
    " error TEXT NOT NULL,"
    " traceback TEXT DEFAULT '')"
)


class MigrationError(RuntimeError):
    """فشل ترحيل — توقّف فوري بعد ROLLBACK + تسجيل باتصال مستقل."""


class ChecksumMismatch(MigrationError):
    """ترحيل مطبَّق سابقاً لكن نصّه تغيّر (checksum ≠ المسجَّل) — رفض صريح."""


class MigrationGateError(MigrationError):
    """بوابة بيانات غير متوافقة (مثل stock سالب) — إيقاف قبل أي إنشاء."""


class MigrationDeferredError(MigrationGateError):
    """ترحيل مؤجَّل بشروط (0010): لا يُسجَّل ولا يُعدّ خطأ — يُعاد لاحقاً
    بعد اكتمال شرطه السابق (§7.1/§7.2 المزامنة تسبق النقل)."""


@dataclass(frozen=True)
class Migration:
    """ترحيل واحد: نص SQL (جمل مفصولة بـ;) أو دالة Python تتلقى الاتصال.

    الدالة fn تُنفَّذ **داخل** معاملة يملكها المحرّك — ممنوع منها COMMIT/ROLLBACK.
    """
    version: str
    sql: str = ""
    fn: Optional[Callable[[sqlite3.Connection], None]] = None
    description: str = ""

    def __post_init__(self) -> None:
        if not self.version or not self.version.strip():
            raise ValueError("version مطلوب")
        if bool(self.sql.strip()) == bool(self.fn):
            raise ValueError(f"{self.version}: حدّد sql أو fn بالضبط واحداً")

    def statements(self) -> list[str]:
        """تفكيك النص إلى جمل مفردة (execute لكل جملة — لا executescript)."""
        if not self.sql.strip():
            return []
        out = []
        for part in self.sql.split(";"):
            body = part.strip()
            if not body:
                continue
            # جملة كلها تعليقات؟ تُتجاهل
            code_lines = [l for l in body.splitlines()
                          if l.strip() and not l.strip().startswith("--")]
            if code_lines:
                out.append(body)
        return out

    def checksum(self) -> str:
        """sha256 ل المصدر: نص SQL الخام أو مصدر الدالة (شرط5.7)."""
        src = self.sql.strip() if self.sql.strip() else inspect.getsource(self.fn)
        return hashlib.sha256(src.encode("utf-8")).hexdigest()


# ===== Registry — فارغ في هذه الخطوة (لا جداول ERP بعد) =====
MIGRATIONS: list[Migration] = []


def register(m: Migration) -> Migration:
    """إدراج ترحيل في السجل — يمنع تكرار الإصدار."""
    if any(x.version == m.version for x in MIGRATIONS):
        raise ValueError(f"ترحيل مكرر في السجل: {m.version}")
    MIGRATIONS.append(m)
    return m


def _connect(db_path) -> sqlite3.Connection:
    """اتصال المحرّك: تحكم يدوي كامل + foreign_keys مطابق لـget_conn (R2)."""
    p = Path(db_path)
    if p.parent and not p.parent.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), isolation_level=None, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=8000")
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    return conn


def integrity_ok(path) -> tuple[bool, str]:
    c = sqlite3.connect(str(path), timeout=10)
    try:
        r = c.execute("PRAGMA integrity_check").fetchone()
        return bool(r and r[0] == "ok"), (r[0] if r else "fail")
    finally:
        c.close()


def backup_before_migration(db_path, tag: str = "pre_migration") -> Path:
    """نسخة احتياطية عبر SQLite Backup API (آمنة مع WAL) + فحص سلامة.

    الفشل (نسخة تالفة) = استثناء → إيقاف الترحيل قبل لمس أي شيء (§6.4).
    """
    db_path = Path(db_path)
    # ميكروثانية + اسم القاعدة: تفرّد مطلق حتى مع عدة قواعد في نفس اللحظة
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    dest = db_path.parent / "backups" / f"{tag}_{db_path.stem}_{ts}.db"
    dest.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(str(db_path), timeout=15)
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    ok, msg = integrity_ok(dest)
    if not ok:
        try:
            dest.unlink()
        except OSError:
            pass
        raise MigrationError(f"نسخة احتياطية تالفة: {msg} — أُوقف الترحيل")
    return dest


def _log_error(db_path, version: str, exc: BaseException) -> None:
    """تسجيل الخطأ **باتصال مستقل بعد ROLLBACK** (شرط5.9 — G3)."""
    conn = sqlite3.connect(str(Path(db_path)), isolation_level=None, timeout=15)
    try:
        conn.execute("PRAGMA busy_timeout=8000")
        conn.execute(
            "INSERT INTO migration_errors (version, failed_at, error, traceback)"
            " VALUES (?,?,?,?)",
            (version,
             datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
             f"{type(exc).__name__}: {exc}",
             traceback.format_exc()),
        )
    finally:
        conn.close()


def applied_versions(db_path) -> dict[str, str]:
    """قراءة السجل: version → checksum (بلا إنشاء شيء إن لم يكن موجوداً)."""
    if not Path(db_path).exists():
        return {}
    conn = sqlite3.connect(str(Path(db_path)), isolation_level=None, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
        ).fetchone()
        if not row:
            return {}
        return {r["version"]: r["checksum"]
                for r in conn.execute("SELECT version, checksum FROM schema_migrations")}
    finally:
        conn.close()


def run_migrations(db_path, migrations: Optional[Sequence[Migration]] = None) -> dict:
    """تنفيذ الترحيلات المعلَّقة بالترتيب — التقرير: applied / skipped /
    backup / deferred (مؤجَّل بلا خطأ مثل0010).

    التدفّق (§6.1): جداول تحكم (autocommit) ← فحص checksums
    ← لكل ترحيل: BEGIN IMMEDIATE ← تنفيذ ← [نسخة واحدة قبل أول حفظ]
    ← INSERT السجل داخل Tx ← COMMIT
    ← عند الفشل: ROLLBACK ← اتصال مستقل يسجّل الخطأ ← إيقاف فوري.

    النسخة (M-1): تُؤخذ مرة واحدة فقط داخل دورة التنفيذ — قبل COMMIT
    لأول ترحيل ناجح (أي قبل أن يصبح أي تغيير محفوظاً). ترحيل مؤجَّل
    يرفض قبل أي كتابة → إن كان كل المتبق مؤجَّلاً فلا نسخة إطلاقاً
    (report["backup"] = None) ولا تراكم عند إعادة التشغيل.
    """
    items = list(MIGRATIONS if migrations is None else migrations)
    versions = [m.version for m in items]
    if len(set(versions)) != len(versions):
        raise ValueError("إصدارات مكررة في قائمة الترحيلات")

    report: dict = {"applied": [], "skipped": [], "backup": None,
                    "deferred": []}
    conn = _connect(db_path)
    try:
        #1) جداول التحكم — autocommit خارج أي معاملة (شرط5.1/5.2)
        conn.execute(_CONTROL_SCHEMA)
        conn.execute(_ERRORS_SCHEMA)

        #2) قراءة المسجَّل + فحص checksum للكل قبل أي تنفيذ (شرط5.7)
        applied = {r["version"]: r["checksum"]
                   for r in conn.execute("SELECT version, checksum FROM schema_migrations")}
        for m in items:
            if m.version in applied and applied[m.version] != m.checksum():
                raise ChecksumMismatch(
                    f"{m.version}: checksum المسجَّل لا يطابق المصدر — "
                    "ترحيل مطبَّق سابقاً لا يُعدَّل (رفض التنفيذ)"
                )
        report["skipped"] = [m.version for m in items if m.version in applied]
        pending = [m for m in items if m.version not in applied]
        if not pending:
            return report

        #3) التنفيذ بالترتيب — نسخة احتياطية واحدة قبل أول تغيير يُحفظ
        # (شرط5.3/5.4 + إصلاح M-1): التغييرات داخل Tx غير مُرحَّلة بعد،
        # فنسخة باتصال مستقل ترى الحالة قبل COMMIT. ترحيل مؤجَّل يرفع
        # قبل أي كتابة → بلا نسخة إن كان كل المتبق مؤجَّلاً.
        backup_done = False
        for m in pending:
            t0 = time.time()
            try:
                conn.execute(BEGIN_SQL)
                if m.fn is not None:
                    m.fn(conn)
                else:
                    for st in m.statements():
                        conn.execute(st)
                if not backup_done:
                    report["backup"] = str(backup_before_migration(db_path))
                    backup_done = True
                ms = int((time.time() - t0) * 1000)
                conn.execute(
                    "INSERT INTO schema_migrations (version, applied_at, checksum,"
                    " duration_ms) VALUES (?,?,?,?)",
                    (m.version,
                     datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                     m.checksum(), ms),
                )
                conn.execute("COMMIT")
                report["applied"].append(m.version)
            except MigrationDeferredError:
                # تأجيل متوقَّع (0010): تراجع بلا تسجيل ولا خطأ — يُعاد
                # في تشغيل لاحق بعد تجهيز شرطه السابق
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                report["deferred"].append(m.version)
                continue
            except Exception as exc:
                try:
                    conn.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                _log_error(db_path, m.version, exc)
                raise MigrationError(
                    f"فشل الترحيل {m.version}: {exc} — تراجع كامل + سجّل في migration_errors"
                ) from exc
        return report
    finally:
        conn.close()


# ===== المرحلة3، الخطوة2 — الترحيلات المعتمدة (0000 + 0001) =====
# نطاق هذه الخطوة (طلب صريح): بوابة0000 + جدول warehouses + المخزن MAIN فقط.
# warehouse_stock وفهارسها و0002+ مؤجلة لخطوات لاحقة بموافقة — لا يُنشئ هذا
# الملف أي جدول ERP غير المعتمد هنا.

_WHS_0001_SQL = """
CREATE TABLE IF NOT EXISTS warehouses (
  id INTEGER PRIMARY KEY,
  code TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  is_default INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  address TEXT DEFAULT '',
  created_at TEXT NOT NULL
);
INSERT OR IGNORE INTO warehouses (code, name, is_default, active, address, created_at)
VALUES ('MAIN', 'المخزن الرئيسي', 1, 1, '', datetime('now', 'localtime'));
"""


def _preflight_0000(conn: sqlite3.Connection) -> None:
    """0000 — بوابة توافق البيانات القديمة: قراءة فقط، لا تعديل أي رصيد.

    · فحص بنية قديمة: وجود products وعمود stock (قاعدة جديدة = تجاوز)
    · الفحص الحسابي بـ COALESCE(stock, 0) — الـNULL يُعامَل صفراً لا عيباً
    · أي رصيد سالب → MigrationGateError يوقف الترحيل قبل0001 (شرط5.10)
    """
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "products" not in tables:
        return  # قاعدة جديدة — لا بيانات قديمة للفحص
    cols = [r[1] for r in conn.execute("PRAGMA table_info(products)")]
    if "stock" not in cols:
        raise MigrationGateError(
            "بنية غير متوقعة: جدول products موجود لكن عمود stock مفقود")
    bad = conn.execute(
        "SELECT COUNT(*) FROM products WHERE COALESCE(stock, 0) < 0"
    ).fetchone()[0]
    if bad:
        sample = conn.execute(
            "SELECT id, name_ar, stock FROM products "
            "WHERE COALESCE(stock, 0) < 0 LIMIT 20"
        ).fetchall()
        listing = ", ".join(f"#{r[0]} {r[1]} ({r[2]})" for r in sample)
        raise MigrationGateError(
            f"بيانات قديمة غير متوافقة: {bad} منتج برصيد سالب — "
            f"أصلحها يدوياً من شاشة المنتجات (لن يُعدَّل أي رصيد تلقائياً). "
            f"عيّنة: {listing}")


if not any(m.version == "0000_preflight_data" for m in MIGRATIONS):
    register(Migration(
        version="0000_preflight_data",
        fn=_preflight_0000,
        description="بوابة: بنية قديمة + COALESCE(stock,0) — إيقاف عند السالب",
    ))
if not any(m.version == "0001_warehouses" for m in MIGRATIONS):
    register(Migration(
        version="0001_warehouses",
        sql=_WHS_0001_SQL,
        description="جدول warehouses + المخزن MAIN (INSERT OR IGNORE — بلا تكرار)",
    ))

# ===== المرحلة3 — Migration 0002_warehouse_stock (بنية فقط — معتمد) =====
# نطاق معتمد (2026-11-28): الجدول + الفهرسان فقط — بلا نقل أرصدة (backfill
# مؤجل إلى0010 بعد تفعيل sync_main_stock — docs §6.2/§6.3).
# DDL مطابق حرفياً لـ§6.1/§6.2 المعتمد — **النص أدناه لم يتغيّر حرفياً**.

_WHS_0002_SQL = """
CREATE TABLE IF NOT EXISTS warehouse_stock (
  id INTEGER PRIMARY KEY,
  warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
  product_id INTEGER NOT NULL REFERENCES products(id),
  qty REAL NOT NULL DEFAULT 0 CHECK (qty >= 0),
  updated_at TEXT NOT NULL,
  UNIQUE (warehouse_id, product_id)
);
CREATE INDEX IF NOT EXISTS idx_whstock_wh ON warehouse_stock(warehouse_id);
CREATE INDEX IF NOT EXISTS idx_whstock_product ON warehouse_stock(product_id);
"""

# جمل الـDDL عبر مقسّم المحرك نفسه (Migration مساعد — غير مسجَّل، لا أثر على السجل)
_WHS_0002_STMTS = Migration(version="_split_0002", sql=_WHS_0002_SQL).statements()


def _validate_warehouse_stock(conn: sqlite3.Connection,
                              create_sql: str) -> list[str]:
    """فحص بنائي لجدول موجود مسبقاً مقابل البنية المعتمدة — قراءة فقط.

    يعيد قائمة المشكلات (فارغة = مطابق). لا DROP ولا إعادة إنشاء ولا أي كتابة.
    قيم المقارنة مأخوذة تجريبياً من جدول أنشأه _WHS_0002_SQL نفسه.
    """
    problems: list[str] = []

    #1) الأعمدة: الاسم + النوع + NOT NULL + الافتراضي + المفتاح الأساسي
    expected_cols = {
        "id":           ("INTEGER", 0, None, 1),
        "warehouse_id": ("INTEGER", 1, None, 0),
        "product_id":   ("INTEGER", 1, None, 0),
        "qty":          ("REAL", 1, "0", 0),
        "updated_at":   ("TEXT", 1, None, 0),
    }
    actual_cols = {}
    for r in conn.execute("PRAGMA table_info(warehouse_stock)"):
        actual_cols[r[1]] = (str(r[2]).upper(), r[3], r[4], r[5])
    missing = sorted(set(expected_cols) - set(actual_cols))
    extra = sorted(set(actual_cols) - set(expected_cols))
    if missing:
        problems.append(f"أعمدة ناقصة: {missing}")
    if extra:
        problems.append(f"أعمدة زائدة: {extra}")
    for name, exp in expected_cols.items():
        got = actual_cols.get(name)
        if got is not None and got != exp:
            problems.append(f"عمود {name}: {got} != المتوقع {exp}")

    #2) UNIQUE (warehouse_id, product_id) — أي فهرس فريد يغطي الزوج بالضبط
    uniq_ok = False
    for r in conn.execute("PRAGMA index_list(warehouse_stock)"):
        # (seq, name, unique, origin, partial)
        if r[2] == 1 and r[4] == 0:
            cols = [i[2] for i in conn.execute(f"PRAGMA index_info({r[1]})")]
            if set(cols) == {"warehouse_id", "product_id"}:
                uniq_ok = True
                break
    if not uniq_ok:
        problems.append("UNIQUE (warehouse_id, product_id) مفقود")

    #3) Foreign Keys: كلاهما NO ACTION إلى warehouses وproducts (§5.2)
    expected_fk = {
        ("warehouses", "warehouse_id", "id", "NO ACTION"),
        ("products", "product_id", "id", "NO ACTION"),
    }
    actual_fk = set()
    for r in conn.execute("PRAGMA foreign_key_list(warehouse_stock)"):
        # (id, seq, table, from, to, on_update, on_delete, match)
        actual_fk.add((r[2], r[3], r[4], r[6]))
    if actual_fk != expected_fk:
        problems.append(f"FK غير مطابقة: {sorted(actual_fk)}")

    #4) CHECK (qty >= 0) — على مستوى النص المخزَّن (بمسافات أو بلاها)
    norm_spaced = " ".join(create_sql.split())
    norm_tight = create_sql.replace(" ", "").replace("\n", "").replace("\t", "")
    if not ("CHECK (qty >= 0)" in norm_spaced or "CHECK(qty>=0)" in norm_tight):
        problems.append("CHECK (qty >= 0) مفقود")

    return problems


def _fn_0002(conn: sqlite3.Connection) -> None:
    """0002 — بنية warehouse_stock + الفهرسان مع تحقق بنيوي (قراءة فقط).

    · جدول غائب → تنفيذ _WHS_0002_SQL المعتمد (3 جمل) كما هو.
    · جدول موجود **مطابق** → تنفيذه نفسه (IF NOT EXISTS = بلا أثر على الجدول
      + الفهرس الناقص يُنشأ) — سلوك «مطابق مع فهرس ناقص».
    · جدول موجود **غير مطابق** → MigrationGateError برسالة واضحة → المحرك
      ROLLBACK + تسجيل الخطأ → **لا يُسجَّل كمطبَّق** — والجدول القائم وصفوفه
      تبقى كما هي (بلا DROP وبلا إعادة إنشاء — ولا أي لمس لـproducts).
    """
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table'"
        " AND name='warehouse_stock'").fetchone()
    if row is not None:
        problems = _validate_warehouse_stock(conn, row[0] or "")
        if problems:
            raise MigrationGateError(
                "بنية warehouse_stock غير مطابقة للتصميم المعتمد — أُوقف"
                "0002 (لا يُسجَّل ولا يُعدَّل الجدول القائم): "
                + " · ".join(problems))
    for st in _WHS_0002_STMTS:
        conn.execute(st)


if not any(m.version == "0002_warehouse_stock" for m in MIGRATIONS):
    register(Migration(
        version="0002_warehouse_stock",
        fn=_fn_0002,
        description="جدول warehouse_stock + الفهرسان — بنية فقط + تحقق بنيوي"
                    " (بلا نقل بيانات)",
    ))


# ===== المرحلة3 — توسعة0003–0010 (تُضاف تباعاً — لا يُغيَّر ما سبقها) =====

def _table_problems(conn: sqlite3.Connection, table: str, cols: dict,
                    uniques: Sequence[Sequence[str]] = (),
                    fks: Sequence[Sequence[str]] = (),
                    checks: Sequence[str] = ()) -> list[str]:
    """فحص جدول موجود مسبقاً مقابل البنية المتوقعة — قراءة فقط.

    cols = {الاسم: (TYPE, notnull, default, pk)} كما يعيده PRAGMA table_info.
    جدول غائب = [] (سيُنشأ). لا DROP ولا إعادة إنشاء ولا أي كتابة.
    """
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
        (table,)).fetchone()
    if row is None:
        return []
    problems: list[str] = []
    actual = {}
    for r in conn.execute(f"PRAGMA table_info({table})"):
        actual[r[1]] = (str(r[2]).upper(), r[3], r[4], r[5])
    missing = sorted(set(cols) - set(actual))
    extra = sorted(set(actual) - set(cols))
    if missing:
        problems.append(f"{table}: أعمدة ناقصة {missing}")
    if extra:
        problems.append(f"{table}: أعمدة زائدة {extra}")
    for name, exp in cols.items():
        got = actual.get(name)
        if got is not None and got != exp:
            problems.append(f"{table}.{name}: {got} != {exp}")
    have_u = set()
    for r in conn.execute(f"PRAGMA index_list({table})"):
        if r[2] == 1 and r[4] == 0:
            have_u.add(frozenset(
                i[2] for i in conn.execute(f"PRAGMA index_info({r[1]})")))
    for u in uniques:
        if frozenset(u) not in have_u:
            problems.append(f"{table}: UNIQUE {sorted(u)} مفقود")
    have_fk = set()
    for r in conn.execute(f"PRAGMA foreign_key_list({table})"):
        have_fk.add((r[2], r[3], r[4], r[6]))
    if have_fk != {tuple(x) for x in fks}:
        problems.append(f"{table}: FK غير مطابق {sorted(have_fk)}")
    stored = " ".join((row[0] or "").split())
    for c in checks:
        if " ".join(c.split()) not in stored:
            problems.append(f"{table}: CHECK ({c}) مفقود")
    return problems


def _stmts(sql: str) -> list[str]:
    """تفكيك نص SQL إلى جمل — نفس منطق Migration.statements() (بلا تسجيل)."""
    return Migration(version="_ddl_split", sql=sql).statements()


# ---------- 0003_audit_log ----------

_AUDIT_0003_SQL = """-- 0003_audit_log
CREATE TABLE IF NOT EXISTS audit_log (
  id             INTEGER PRIMARY KEY,
  created_at     TEXT NOT NULL,
  user_id        INTEGER,                    -- بلا FK عمداً: يبقى بعد حذف المستخدم (شرط4.12)
  username       TEXT NOT NULL DEFAULT '',   -- اسم المستخدم وقت تنفيذ العملية (شرط4.11)
  action         TEXT NOT NULL,              -- login|logout|product.create|product.update|
                                             -- price.update|invoice.return|invoice.delete|
                                             -- sale|purchase|po.receive|debt.pay|
                                             -- stock.transfer|inventory.approve|stock.adjust|
                                             -- settings|backup|restore|user.delete|migration.error
  entity         TEXT DEFAULT '',
  entity_id      TEXT DEFAULT '',
  before_json    TEXT,                       -- JSON الحالة قبل (إن وُجدت)
  after_json    TEXT,                       -- JSON الحالة بعد
  correlation_id TEXT NOT NULL DEFAULT '',   -- مُولَّد لكل عملية؛ يجمع صفوفها (شرط4.10)
  device         TEXT DEFAULT '',
  ip             TEXT DEFAULT '',
  result         TEXT NOT NULL DEFAULT 'ok'  -- ok | denied | error
);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at);
CREATE INDEX IF NOT EXISTS idx_audit_user    ON audit_log(user_id);
CREATE INDEX IF NOT EXISTS idx_audit_action  ON audit_log(action, created_at);
CREATE INDEX IF NOT EXISTS idx_audit_corr    ON audit_log(correlation_id);
CREATE INDEX IF NOT EXISTS idx_audit_entity  ON audit_log(entity, entity_id);"""

_AUDIT_0003_COLS = {
    "id":             ("INTEGER", 0, None, 1),
    "created_at":     ("TEXT", 1, None, 0),
    "user_id":        ("INTEGER", 0, None, 0),
    "username":       ("TEXT", 1, "''", 0),
    "action":         ("TEXT", 1, None, 0),
    "entity":         ("TEXT", 0, "''", 0),
    "entity_id":      ("TEXT", 0, "''", 0),
    "before_json":    ("TEXT", 0, None, 0),
    "after_json":     ("TEXT", 0, None, 0),
    "correlation_id": ("TEXT", 1, "''", 0),
    "device":         ("TEXT", 0, "''", 0),
    "ip":             ("TEXT", 0, "''", 0),
    "result":         ("TEXT", 1, "'ok'", 0),
}


def _fn_0003(conn: sqlite3.Connection) -> None:
    """0003 — audit_log +5 فهارس: بلا FK (شرط4.12) + لقطة username + correlation_id.

    · جدول غائب → إنشاء بالـDDL المعتمد كما هو.
    · موجود مطابق → لا أثر (IF NOT EXISTS) + تحقق بعد الإنشاء من الفهارس.
    · موجود غير مطابق → MigrationGateError → ROLLBACK بلا تسجيل (نمط0002).
    """
    problems = _table_problems(conn, "audit_log", _AUDIT_0003_COLS)
    if problems:
        raise MigrationGateError(
            "بنية audit_log غير مطابقة للتصميم المعتمد — أُوقف0003"
            " (لا يُسجَّل ولا يُعدَّل الجدول القائم): " + " · ".join(problems))
    for st in _stmts(_AUDIT_0003_SQL):
        conn.execute(st)
    have = {r[1] for r in conn.execute("PRAGMA index_list(audit_log)")}
    want = {"idx_audit_created", "idx_audit_user", "idx_audit_action",
            "idx_audit_corr", "idx_audit_entity"}
    if not want <= have:
        raise MigrationGateError(
            f"audit_log: فهارس مفقودة بعد الإنشاء {sorted(want - have)}")


if not any(m.version == "0003_audit_log" for m in MIGRATIONS):
    register(Migration(
        version="0003_audit_log",
        fn=_fn_0003,
        description="audit_log (لقطة username + correlation_id بلا FK/بلا حذف)"
                    " +5 فهارس",
    ))


# ---------- 0004_inventory ----------

_INV_0004_SQL = """-- 0004_inventory
CREATE TABLE IF NOT EXISTS inventory_sessions (
  id               INTEGER PRIMARY KEY,
  session_no       TEXT UNIQUE NOT NULL,      -- CNT-YYYYMMDD-###
  scope            TEXT NOT NULL DEFAULT 'all',      -- all | category
  category_id      INTEGER REFERENCES categories(id),
  warehouse_id     INTEGER REFERENCES warehouses(id), -- NULL = MAIN
  status           TEXT NOT NULL DEFAULT 'draft',     -- draft | approved | cancelled
  note             TEXT DEFAULT '',
  created_at       TEXT NOT NULL,
  created_by       INTEGER,
  created_by_name  TEXT DEFAULT '',           -- لقطة اسم المستخدم
  approved_at      TEXT,
  approved_by      INTEGER,
  approved_by_name TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS inventory_session_items (
  id          INTEGER PRIMARY KEY,
  session_id  INTEGER NOT NULL REFERENCES inventory_sessions(id) ON DELETE CASCADE,
  product_id  INTEGER NOT NULL REFERENCES products(id),
  system_qty  REAL NOT NULL,                  -- الكمية النظامية وقت الجرد
  actual_qty  REAL NOT NULL,                  -- الكمية الفعلية المعدودة
  diff        REAL NOT NULL,                  -- actual - system
  UNIQUE (session_id, product_id)
);
CREATE INDEX IF NOT EXISTS idx_inv_items_session ON inventory_session_items(session_id);"""

_INV_SESSIONS_COLS = {
    "id":              ("INTEGER", 0, None, 1),
    "session_no":      ("TEXT", 1, None, 0),
    "scope":           ("TEXT", 1, "'all'", 0),
    "category_id":     ("INTEGER", 0, None, 0),
    "warehouse_id":    ("INTEGER", 0, None, 0),
    "status":          ("TEXT", 1, "'draft'", 0),
    "note":            ("TEXT", 0, "''", 0),
    "created_at":      ("TEXT", 1, None, 0),
    "created_by":      ("INTEGER", 0, None, 0),
    "created_by_name": ("TEXT", 0, "''", 0),
    "approved_at":     ("TEXT", 0, None, 0),
    "approved_by":     ("INTEGER", 0, None, 0),
    "approved_by_name": ("TEXT", 0, "''", 0),
}
_INV_ITEMS_COLS = {
    "id":         ("INTEGER", 0, None, 1),
    "session_id": ("INTEGER", 1, None, 0),
    "product_id": ("INTEGER", 1, None, 0),
    "system_qty": ("REAL", 1, None, 0),
    "actual_qty": ("REAL", 1, None, 0),
    "diff":       ("REAL", 1, None, 0),
}


def _fn_0004(conn: sqlite3.Connection) -> None:
    """0004 — جلسات الجرد وبنودها (بنية فقط — لا يلمس سلوك البيع)."""
    problems = (
        _table_problems(
            conn, "inventory_sessions", _INV_SESSIONS_COLS,
            uniques=(("session_no",),),
            fks=(("categories", "category_id", "id", "NO ACTION"),
                 ("warehouses", "warehouse_id", "id", "NO ACTION")))
        + _table_problems(
            conn, "inventory_session_items", _INV_ITEMS_COLS,
            uniques=(("session_id", "product_id"),),
            fks=(("inventory_sessions", "session_id", "id", "CASCADE"),
                 ("products", "product_id", "id", "NO ACTION"))))
    if problems:
        raise MigrationGateError(
            "بنية جداول الجرد غير مطابقة للتصميم المعتمد — أُوقف0004"
            " (لا يُسجَّل ولا تُعدَّل الجداول القائمة): " + " · ".join(problems))
    for st in _stmts(_INV_0004_SQL):
        conn.execute(st)
    have = {r[1] for r in conn.execute(
        "PRAGMA index_list(inventory_session_items)")}
    if "idx_inv_items_session" not in have:
        raise MigrationGateError("inventory_session_items: الفهرس الناقص"
                                 " idx_inv_items_session غير موجود بعد الإنشاء")


if not any(m.version == "0004_inventory" for m in MIGRATIONS):
    register(Migration(
        version="0004_inventory",
        fn=_fn_0004,
        description="inventory_sessions + items (UNIQUE زوج · CASCADE بنود"
                    " · بلا لمس البيع)",
    ))


# ---------- 0005_transfers ----------

_TRF_0005_SQL = """-- 0005_transfers
CREATE TABLE IF NOT EXISTS stock_transfers (
  id                 INTEGER PRIMARY KEY,
  transfer_no        TEXT UNIQUE NOT NULL,    -- TRF-YYYYMMDD-###
  from_warehouse_id  INTEGER NOT NULL REFERENCES warehouses(id),
  to_warehouse_id    INTEGER NOT NULL REFERENCES warehouses(id),
  status             TEXT NOT NULL DEFAULT 'draft',  -- draft | sent | cancelled
  note               TEXT DEFAULT '',
  created_at         TEXT NOT NULL,
  created_by         INTEGER,
  created_by_name    TEXT DEFAULT '',
  sent_at            TEXT,
  sent_by            INTEGER,
  sent_by_name       TEXT DEFAULT '',
  CHECK (from_warehouse_id <> to_warehouse_id)      -- شرط4.4: منع التحويل لنفس المخزن
);

CREATE TABLE IF NOT EXISTS stock_transfer_items (
  id           INTEGER PRIMARY KEY,
  transfer_id  INTEGER NOT NULL REFERENCES stock_transfers(id) ON DELETE CASCADE,
  product_id   INTEGER NOT NULL REFERENCES products(id),
  qty          REAL NOT NULL CHECK (qty > 0),
  UNIQUE (transfer_id, product_id)
);
CREATE INDEX IF NOT EXISTS idx_trf_status ON stock_transfers(status, created_at);"""

_TRF_COLS = {
    "id":                ("INTEGER", 0, None, 1),
    "transfer_no":       ("TEXT", 1, None, 0),
    "from_warehouse_id": ("INTEGER", 1, None, 0),
    "to_warehouse_id":   ("INTEGER", 1, None, 0),
    "status":            ("TEXT", 1, "'draft'", 0),
    "note":              ("TEXT", 0, "''", 0),
    "created_at":        ("TEXT", 1, None, 0),
    "created_by":        ("INTEGER", 0, None, 0),
    "created_by_name":   ("TEXT", 0, "''", 0),
    "sent_at":           ("TEXT", 0, None, 0),
    "sent_by":           ("INTEGER", 0, None, 0),
    "sent_by_name":      ("TEXT", 0, "''", 0),
}
_TRF_ITEMS_COLS = {
    "id":          ("INTEGER", 0, None, 1),
    "transfer_id": ("INTEGER", 1, None, 0),
    "product_id":  ("INTEGER", 1, None, 0),
    "qty":         ("REAL", 1, None, 0),
}


def _fn_0005(conn: sqlite3.Connection) -> None:
    """0005 — التحويلات: from≠to (CHECK) · qty>0 · UNIQUE · حماية الرصيد."""
    problems = (
        _table_problems(
            conn, "stock_transfers", _TRF_COLS,
            uniques=(("transfer_no",),),
            fks=(("warehouses", "from_warehouse_id", "id", "NO ACTION"),
                 ("warehouses", "to_warehouse_id", "id", "NO ACTION")),
            checks=("from_warehouse_id <> to_warehouse_id",))
        + _table_problems(
            conn, "stock_transfer_items", _TRF_ITEMS_COLS,
            uniques=(("transfer_id", "product_id"),),
            fks=(("stock_transfers", "transfer_id", "id", "CASCADE"),
                 ("products", "product_id", "id", "NO ACTION")),
            checks=("qty > 0",)))
    if problems:
        raise MigrationGateError(
            "بنية جداول التحويلات غير مطابقة للتصميم المعتمد — أُوقف0005"
            " (لا يُسجَّل ولا تُعدَّل الجداول القائمة): " + " · ".join(problems))
    for st in _stmts(_TRF_0005_SQL):
        conn.execute(st)
    have = {r[1] for r in conn.execute("PRAGMA index_list(stock_transfers)")}
    if "idx_trf_status" not in have:
        raise MigrationGateError("stock_transfers: الفهرس idx_trf_status"
                                 " غير موجود بعد الإنشاء")


if not any(m.version == "0005_transfers" for m in MIGRATIONS):
    register(Migration(
        version="0005_transfers",
        fn=_fn_0005,
        description="stock_transfers + items — CHECK from≠to · qty>0 ·"
                    " UNIQUE · CASCADE (شرط4.3–4.6)",
    ))


# ---------- 0006_purchase_orders ----------

_PO_0006_SQL = """-- 0006_purchase_orders
CREATE TABLE IF NOT EXISTS purchase_orders (
  id            INTEGER PRIMARY KEY,
  po_no         TEXT UNIQUE NOT NULL,         -- PO-YYYYMMDD-###
  supplier_id   INTEGER REFERENCES suppliers(id),
  status        TEXT NOT NULL DEFAULT 'draft', -- draft|ordered|partial|received|cancelled
  expected_date TEXT,
  total         REAL NOT NULL DEFAULT 0,
  note          TEXT DEFAULT '',
  created_at    TEXT NOT NULL,
  created_by    INTEGER,
  ordered_at    TEXT,
  closed_at     TEXT
);

CREATE TABLE IF NOT EXISTS purchase_order_items (
  id            INTEGER PRIMARY KEY,
  po_id         INTEGER NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
  product_id    INTEGER REFERENCES products(id),   -- NULL = منتج جديد يُنشأ عند الاستلام
  name          TEXT NOT NULL,
  qty_ordered   REAL NOT NULL CHECK (qty_ordered > 0),
  qty_received  REAL NOT NULL DEFAULT 0 CHECK (qty_received >= 0),
  cost          REAL NOT NULL DEFAULT 0,
  CHECK (qty_received <= qty_ordered)              -- شرط4.9: لا تجاوز الكمية المطلوبة
);

CREATE TABLE IF NOT EXISTS purchase_receipts (
  id           INTEGER PRIMARY KEY,
  receipt_no   TEXT UNIQUE NOT NULL,           -- RCPT-YYYYMMDD-###
  po_id        INTEGER REFERENCES purchase_orders(id),   -- NULL = استلام بدون طلب
  invoice_no   TEXT,                           -- ربط اختياري بـ purchases.invoice_no
  warehouse_id INTEGER REFERENCES warehouses(id),        -- NULL = MAIN
  received_at  TEXT NOT NULL,
  received_by  INTEGER,
  received_by_name TEXT DEFAULT '',
  note         TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS purchase_receipt_items (
  id           INTEGER PRIMARY KEY,
  receipt_id   INTEGER NOT NULL REFERENCES purchase_receipts(id) ON DELETE CASCADE,
  po_item_id   INTEGER REFERENCES purchase_order_items(id),  -- NULL = بدون PO
  product_id   INTEGER REFERENCES products(id),
  name         TEXT NOT NULL,
  qty          REAL NOT NULL CHECK (qty > 0),
  cost         REAL NOT NULL DEFAULT 0,
  UNIQUE (receipt_id, po_item_id)              -- شرط4.7: منع تكرار استلام نفس البند في السند
);
CREATE INDEX IF NOT EXISTS idx_po_supplier ON purchase_orders(supplier_id, status);
CREATE INDEX IF NOT EXISTS idx_po_items    ON purchase_order_items(po_id);"""

_PO_COLS = {
    "id":            ("INTEGER", 0, None, 1),
    "po_no":         ("TEXT", 1, None, 0),
    "supplier_id":   ("INTEGER", 0, None, 0),
    "status":        ("TEXT", 1, "'draft'", 0),
    "expected_date": ("TEXT", 0, None, 0),
    "total":         ("REAL", 1, "0", 0),
    "note":          ("TEXT", 0, "''", 0),
    "created_at":    ("TEXT", 1, None, 0),
    "created_by":    ("INTEGER", 0, None, 0),
    "ordered_at":    ("TEXT", 0, None, 0),
    "closed_at":     ("TEXT", 0, None, 0),
}
_PO_ITEMS_COLS = {
    "id":           ("INTEGER", 0, None, 1),
    "po_id":        ("INTEGER", 1, None, 0),
    "product_id":   ("INTEGER", 0, None, 0),
    "name":         ("TEXT", 1, None, 0),
    "qty_ordered":  ("REAL", 1, None, 0),
    "qty_received": ("REAL", 1, "0", 0),
    "cost":         ("REAL", 1, "0", 0),
}
_PRC_COLS = {
    "id":              ("INTEGER", 0, None, 1),
    "receipt_no":      ("TEXT", 1, None, 0),
    "po_id":           ("INTEGER", 0, None, 0),
    "invoice_no":      ("TEXT", 0, None, 0),
    "warehouse_id":    ("INTEGER", 0, None, 0),
    "received_at":     ("TEXT", 1, None, 0),
    "received_by":     ("INTEGER", 0, None, 0),
    "received_by_name": ("TEXT", 0, "''", 0),
    "note":            ("TEXT", 0, "''", 0),
}
_PRC_ITEMS_COLS = {
    "id":         ("INTEGER", 0, None, 1),
    "receipt_id": ("INTEGER", 1, None, 0),
    "po_item_id": ("INTEGER", 0, None, 0),
    "product_id": ("INTEGER", 0, None, 0),
    "name":       ("TEXT", 1, None, 0),
    "qty":        ("REAL", 1, None, 0),
    "cost":       ("REAL", 1, "0", 0),
}


def _fn_0006(conn: sqlite3.Connection) -> None:
    """0006 — أوامر الشراء والفاتورة والاستلام: استلام جزئي + منع التجاوز."""
    problems = (
        _table_problems(
            conn, "purchase_orders", _PO_COLS,
            uniques=(("po_no",),),
            fks=(("suppliers", "supplier_id", "id", "NO ACTION"),))
        + _table_problems(
            conn, "purchase_order_items", _PO_ITEMS_COLS,
            fks=(("purchase_orders", "po_id", "id", "CASCADE"),
                 ("products", "product_id", "id", "NO ACTION")),
            checks=("qty_ordered > 0", "qty_received >= 0",
                    "qty_received <= qty_ordered"))
        + _table_problems(
            conn, "purchase_receipts", _PRC_COLS,
            uniques=(("receipt_no",),),
            fks=(("purchase_orders", "po_id", "id", "NO ACTION"),
                 ("warehouses", "warehouse_id", "id", "NO ACTION")))
        + _table_problems(
            conn, "purchase_receipt_items", _PRC_ITEMS_COLS,
            uniques=(("receipt_id", "po_item_id"),),
            fks=(("purchase_receipts", "receipt_id", "id", "CASCADE"),
                 ("purchase_order_items", "po_item_id", "id", "NO ACTION"),
                 ("products", "product_id", "id", "NO ACTION")),
            checks=("qty > 0",)))
    if problems:
        raise MigrationGateError(
            "بنية جداول المشتريات غير مطابقة للتصميم المعتمد — أُوقف0006"
            " (لا يُسجَّل ولا تُعدَّل الجداول القائمة): " + " · ".join(problems))
    for st in _stmts(_PO_0006_SQL):
        conn.execute(st)
    idx_p = {r[1] for r in conn.execute("PRAGMA index_list(purchase_orders)")}
    idx_i = {r[1] for r in conn.execute(
        "PRAGMA index_list(purchase_order_items)")}
    if not {"idx_po_supplier"} <= idx_p or not {"idx_po_items"} <= idx_i:
        raise MigrationGateError("مشتريات: فهارس idx_po_supplier/idx_po_items"
                                 " غير موجودة بعد الإنشاء")


if not any(m.version == "0006_purchase_orders" for m in MIGRATIONS):
    register(Migration(
        version="0006_purchase_orders",
        fn=_fn_0006,
        description="purchase_orders/items + receipts — استلام جزئي ·"
                    " CHECK لا تجاوز · UNIQUE منع التكرار (شرط4.7–4.9)",
    ))


# ---------- 0007_loyalty_promotions ----------

_LOY_0007_SQL = """-- 0007_loyalty_promotions
CREATE TABLE IF NOT EXISTS loyalty_points (
  id          INTEGER PRIMARY KEY,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  sale_id     INTEGER REFERENCES sales(id),
  delta       REAL NOT NULL,                   -- +كسب / -استبدال
  kind        TEXT NOT NULL CHECK (kind IN ('earn','redeem','adjust')),
  created_at  TEXT NOT NULL,
  note        TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_points_customer ON loyalty_points(customer_id, created_at);

CREATE TABLE IF NOT EXISTS coupons (
  id          INTEGER PRIMARY KEY,
  code        TEXT UNIQUE NOT NULL,
  kind        TEXT NOT NULL CHECK (kind IN ('percent','fixed')),
  value       REAL NOT NULL CHECK (value > 0),
  min_total   REAL NOT NULL DEFAULT 0,
  starts_at   TEXT,
  ends_at     TEXT,
  max_uses    INTEGER NOT NULL DEFAULT 0,      -- 0 = بلا حد
  used_count  INTEGER NOT NULL DEFAULT 0,
  customer_id INTEGER REFERENCES customers(id), -- NULL = عام
  active      INTEGER NOT NULL DEFAULT 1,
  created_at  TEXT NOT NULL,
  created_by  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_coupons_active ON coupons(active, ends_at);

CREATE TABLE IF NOT EXISTS customer_tiers (
  id               INTEGER PRIMARY KEY,
  name             TEXT UNIQUE NOT NULL,
  min_spent        REAL NOT NULL,
  discount_percent REAL NOT NULL DEFAULT 0 CHECK (discount_percent BETWEEN 0 AND 100)
);

CREATE TABLE IF NOT EXISTS promotions (
  id           INTEGER PRIMARY KEY,
  name         TEXT NOT NULL,
  kind         TEXT NOT NULL CHECK (kind IN ('percent','fixed','bxgx','qty_break','category_percent')),
  value        REAL NOT NULL DEFAULT 0,
  buy_qty      REAL,
  get_qty      REAL,
  min_qty      REAL,
  tier_json    TEXT,                           -- [{"min":5,"unit_price":90}, …]
  category_id  INTEGER REFERENCES categories(id),
  scope        TEXT NOT NULL DEFAULT 'retail' CHECK (scope IN ('retail','wholesale','both')),
  customer_id  INTEGER REFERENCES customers(id),
  starts_at    TEXT,
  ends_at      TEXT,
  active       INTEGER NOT NULL DEFAULT 1,
  created_at   TEXT NOT NULL,
  created_by   INTEGER
);

CREATE TABLE IF NOT EXISTS sale_discount_lines (     -- D11: CASCADE عند حذف الفاتورة
  id            INTEGER PRIMARY KEY,
  sale_id       INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
  promotion_id  INTEGER,
  label         TEXT NOT NULL,
  amount        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_disc_sale ON sale_discount_lines(sale_id);"""

_LOY_POINTS_COLS = {
    "id":          ("INTEGER", 0, None, 1),
    "customer_id": ("INTEGER", 1, None, 0),
    "sale_id":     ("INTEGER", 0, None, 0),
    "delta":       ("REAL", 1, None, 0),
    "kind":        ("TEXT", 1, None, 0),
    "created_at":  ("TEXT", 1, None, 0),
    "note":        ("TEXT", 0, "''", 0),
}
_COUPONS_COLS = {
    "id":          ("INTEGER", 0, None, 1),
    "code":        ("TEXT", 1, None, 0),
    "kind":        ("TEXT", 1, None, 0),
    "value":       ("REAL", 1, None, 0),
    "min_total":   ("REAL", 1, "0", 0),
    "starts_at":   ("TEXT", 0, None, 0),
    "ends_at":     ("TEXT", 0, None, 0),
    "max_uses":    ("INTEGER", 1, "0", 0),
    "used_count":  ("INTEGER", 1, "0", 0),
    "customer_id": ("INTEGER", 0, None, 0),
    "active":      ("INTEGER", 1, "1", 0),
    "created_at":  ("TEXT", 1, None, 0),
    "created_by":  ("INTEGER", 0, None, 0),
}
_TIERS_COLS = {
    "id":               ("INTEGER", 0, None, 1),
    "name":             ("TEXT", 1, None, 0),
    "min_spent":        ("REAL", 1, None, 0),
    "discount_percent": ("REAL", 1, "0", 0),
}
_PROMOS_COLS = {
    "id":          ("INTEGER", 0, None, 1),
    "name":        ("TEXT", 1, None, 0),
    "kind":        ("TEXT", 1, None, 0),
    "value":       ("REAL", 1, "0", 0),
    "buy_qty":     ("REAL", 0, None, 0),
    "get_qty":     ("REAL", 0, None, 0),
    "min_qty":     ("REAL", 0, None, 0),
    "tier_json":   ("TEXT", 0, None, 0),
    "category_id": ("INTEGER", 0, None, 0),
    "scope":       ("TEXT", 1, "'retail'", 0),
    "customer_id": ("INTEGER", 0, None, 0),
    "starts_at":   ("TEXT", 0, None, 0),
    "ends_at":     ("TEXT", 0, None, 0),
    "active":      ("INTEGER", 1, "1", 0),
    "created_at":  ("TEXT", 1, None, 0),
    "created_by":  ("INTEGER", 0, None, 0),
}
_DISC_COLS = {
    "id":           ("INTEGER", 0, None, 1),
    "sale_id":      ("INTEGER", 1, None, 0),
    "promotion_id": ("INTEGER", 0, None, 0),
    "label":        ("TEXT", 1, None, 0),
    "amount":       ("REAL", 1, None, 0),
}


def _fn_0007(conn: sqlite3.Connection) -> None:
    """0007 — الولاء والكوبونات والعروض: بلا أي لمس للفواتير القائمة."""
    problems = (
        _table_problems(
            conn, "loyalty_points", _LOY_POINTS_COLS,
            fks=(("customers", "customer_id", "id", "NO ACTION"),
                 ("sales", "sale_id", "id", "NO ACTION")),
            checks=("kind IN ('earn','redeem','adjust')",))
        + _table_problems(
            conn, "coupons", _COUPONS_COLS,
            uniques=(("code",),),
            fks=(("customers", "customer_id", "id", "NO ACTION"),),
            checks=("kind IN ('percent','fixed')", "value > 0"))
        + _table_problems(
            conn, "customer_tiers", _TIERS_COLS,
            uniques=(("name",),),
            checks=("discount_percent BETWEEN 0 AND 100",))
        + _table_problems(
            conn, "promotions", _PROMOS_COLS,
            fks=(("categories", "category_id", "id", "NO ACTION"),
                 ("customers", "customer_id", "id", "NO ACTION")),
            checks=("kind IN ('percent','fixed','bxgx','qty_break',"
                    "'category_percent')",
                    "scope IN ('retail','wholesale','both')"))
        + _table_problems(
            conn, "sale_discount_lines", _DISC_COLS,
            fks=(("sales", "sale_id", "id", "CASCADE"),)))
    if problems:
        raise MigrationGateError(
            "بنية جداول الولاء/العروض غير مطابقة للتصميم المعتمد — أُوقف0007"
            " (لا يُسجَّل ولا تُعدَّل الجداول القائمة): " + " · ".join(problems))
    for st in _stmts(_LOY_0007_SQL):
        conn.execute(st)
    checks_idx = {
        "loyalty_points": "idx_points_customer",
        "coupons": "idx_coupons_active",
        "sale_discount_lines": "idx_disc_sale",
    }
    for tbl, want in checks_idx.items():
        have = {r[1] for r in conn.execute(f"PRAGMA index_list({tbl})")}
        if want not in have:
            raise MigrationGateError(f"{tbl}: الفهرس {want} غير موجود"
                                     " بعد الإنشاء")


if not any(m.version == "0007_loyalty_promotions" for m in MIGRATIONS):
    register(Migration(
        version="0007_loyalty_promotions",
        fn=_fn_0007,
        description="loyalty_points + coupons + tiers + promotions +"
                    " sale_discount_lines (CASCADE D11) — بلا لمس الفواتير",
    ))


# ---------- 0008_branches_sync_devices ----------

_BR_0008_SQL = """-- 0008_branches_sync_devices
CREATE TABLE IF NOT EXISTS branches (
  id         INTEGER PRIMARY KEY,
  code       TEXT UNIQUE NOT NULL,
  name       TEXT NOT NULL,
  is_local   INTEGER NOT NULL DEFAULT 1,
  active     INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_log (
  id            INTEGER PRIMARY KEY,
  created_at    TEXT NOT NULL,
  branch_id     INTEGER,                       -- بلا FK عمداً (لا حظر حذف/تعديل)
  entity        TEXT NOT NULL,
  entity_id     TEXT NOT NULL,
  op            TEXT NOT NULL,
  payload_hash  TEXT DEFAULT '',
  status        TEXT NOT NULL DEFAULT 'ok',    -- ok | conflict | error
  error         TEXT DEFAULT '',
  retries       INTEGER NOT NULL DEFAULT 0,
  applied_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_sync_status ON sync_log(status, created_at);

CREATE TABLE IF NOT EXISTS devices (
  id           INTEGER PRIMARY KEY,
  device_id    TEXT UNIQUE NOT NULL,
  name         TEXT DEFAULT '',
  token_hash   TEXT NOT NULL,                  -- لا تخزين رمز صريح (أمان)
  last_seen_at TEXT,
  revoked      INTEGER NOT NULL DEFAULT 0,
  created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS product_batches (
  id           INTEGER PRIMARY KEY,
  product_id   INTEGER NOT NULL REFERENCES products(id),
  batch_no     TEXT DEFAULT '',
  qty          REAL NOT NULL DEFAULT 0 CHECK (qty >= 0),
  produced_at  TEXT,
  expires_at   TEXT,
  warehouse_id INTEGER REFERENCES warehouses(id),
  created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_batches_expiry ON product_batches(expires_at);
CREATE INDEX IF NOT EXISTS idx_batches_product ON product_batches(product_id);"""

_BRANCHES_COLS = {
    "id":         ("INTEGER", 0, None, 1),
    "code":       ("TEXT", 1, None, 0),
    "name":       ("TEXT", 1, None, 0),
    "is_local":   ("INTEGER", 1, "1", 0),
    "active":     ("INTEGER", 1, "1", 0),
    "created_at": ("TEXT", 1, None, 0),
}
_SYNC_LOG_COLS = {
    "id":           ("INTEGER", 0, None, 1),
    "created_at":   ("TEXT", 1, None, 0),
    "branch_id":    ("INTEGER", 0, None, 0),
    "entity":       ("TEXT", 1, None, 0),
    "entity_id":    ("TEXT", 1, None, 0),
    "op":           ("TEXT", 1, None, 0),
    "payload_hash": ("TEXT", 0, "''", 0),
    "status":       ("TEXT", 1, "'ok'", 0),
    "error":        ("TEXT", 0, "''", 0),
    "retries":      ("INTEGER", 1, "0", 0),
    "applied_at":   ("TEXT", 0, None, 0),
}
_DEVICES_COLS = {
    "id":           ("INTEGER", 0, None, 1),
    "device_id":    ("TEXT", 1, None, 0),
    "name":         ("TEXT", 0, "''", 0),
    "token_hash":   ("TEXT", 1, None, 0),
    "last_seen_at": ("TEXT", 0, None, 0),
    "revoked":      ("INTEGER", 1, "0", 0),
    "created_at":   ("TEXT", 1, None, 0),
}
_BATCHES_COLS = {
    "id":           ("INTEGER", 0, None, 1),
    "product_id":   ("INTEGER", 1, None, 0),
    "batch_no":     ("TEXT", 0, "''", 0),
    "qty":          ("REAL", 1, "0", 0),
    "produced_at":  ("TEXT", 0, None, 0),
    "expires_at":   ("TEXT", 0, None, 0),
    "warehouse_id": ("INTEGER", 0, None, 0),
    "created_at":   ("TEXT", 1, None, 0),
}


def _fn_0008(conn: sqlite3.Connection) -> None:
    """0008 — الفروع/المزامنة/الأجهزة/الدُفعات: بنية فقط بلا أي مزامنة فعلية."""
    problems = (
        _table_problems(
            conn, "branches", _BRANCHES_COLS,
            uniques=(("code",),))
        + _table_problems(
            conn, "sync_log", _SYNC_LOG_COLS,
            fks=(),  # branch_id مرجعي عمداً — بلا FK (§3.7)
            checks=())
        + _table_problems(
            conn, "devices", _DEVICES_COLS,
            uniques=(("device_id",),))
        + _table_problems(
            conn, "product_batches", _BATCHES_COLS,
            fks=(("products", "product_id", "id", "NO ACTION"),
                 ("warehouses", "warehouse_id", "id", "NO ACTION")),
            checks=("qty >= 0",)))
    if problems:
        raise MigrationGateError(
            "بنية جداول الفروع/المزامنة/الأجهزة غير مطابقة — أُوقف0008"
            " (لا يُسجَّل ولا تُعدَّل الجداول القائمة): " + " · ".join(problems))
    for st in _stmts(_BR_0008_SQL):
        conn.execute(st)
    for tbl, want in (("sync_log", "idx_sync_status"),
                      ("product_batches", "idx_batches_expiry"),
                      ("product_batches", "idx_batches_product")):
        have = {r[1] for r in conn.execute(f"PRAGMA index_list({tbl})")}
        if want not in have:
            raise MigrationGateError(f"{tbl}: الفهرس {want} غير موجود"
                                     " بعد الإنشاء")


if not any(m.version == "0008_branches_sync_devices" for m in MIGRATIONS):
    register(Migration(
        version="0008_branches_sync_devices",
        fn=_fn_0008,
        description="branches + sync_log (بلا FK) + devices (token_hash)"
                    " + product_batches — بنية فقط بلا مزامنة فعلية",
    ))


# ---------- 0009_indexes_legacy ----------

_IX_0009_SQL = """-- 0009_indexes_legacy  (كلها IF NOT EXISTS — آمنة على أي نسخة)
-- منتجات / فئات
CREATE INDEX IF NOT EXISTS idx_products_barcode  ON products(barcode);
CREATE INDEX IF NOT EXISTS idx_products_sku      ON products(sku);
CREATE INDEX IF NOT EXISTS idx_products_category ON products(category_id);
-- مبيعات
CREATE INDEX IF NOT EXISTS idx_sales_created    ON sales(created_at);
CREATE INDEX IF NOT EXISTS idx_sales_customer   ON sales(customer_id);
CREATE INDEX IF NOT EXISTS idx_sales_user       ON sales(user_id);
CREATE INDEX IF NOT EXISTS idx_sale_items_sale    ON sale_items(sale_id);
CREATE INDEX IF NOT EXISTS idx_sale_items_product ON sale_items(product_id);
-- حركات مخزون/مشتريات
CREATE INDEX IF NOT EXISTS idx_stock_moves_product    ON stock_moves(product_id, created_at);
CREATE INDEX IF NOT EXISTS idx_stock_moves_created    ON stock_moves(created_at);
CREATE INDEX IF NOT EXISTS idx_purchases_supplier     ON purchases(supplier_id, created_at);
CREATE INDEX IF NOT EXISTS idx_purchase_items_purchase ON purchase_items(purchase_id);
CREATE INDEX IF NOT EXISTS idx_purchase_items_product  ON purchase_items(product_id);
-- عملاء/ديون
CREATE INDEX IF NOT EXISTS idx_customer_ledger_customer ON customer_ledger(customer_id, created_at);
CREATE INDEX IF NOT EXISTS idx_customers_phone          ON customers(phone);
CREATE INDEX IF NOT EXISTS idx_debt_reminders_customer  ON debt_reminders(customer_id);
CREATE INDEX IF NOT EXISTS idx_debt_reminder_log_rem    ON debt_reminder_log(reminder_id);
-- مصاريف/صندوق/جلسات
CREATE INDEX IF NOT EXISTS idx_expenses_created     ON expenses(created_at);
CREATE INDEX IF NOT EXISTS idx_cash_moves_session   ON cash_moves(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_cash_sessions_status ON cash_sessions(status);
-- عامة
CREATE INDEX IF NOT EXISTS idx_holds_created            ON holds(created_at);
CREATE INDEX IF NOT EXISTS idx_login_attempts_created   ON login_attempts(created_at);"""

# (name, table, columns) —22 فهرساً على15 جدولاً من schema init_db
_IX_0009_TARGETS = (
    ("idx_products_barcode", "products", ("barcode",)),
    ("idx_products_sku", "products", ("sku",)),
    ("idx_products_category", "products", ("category_id",)),
    ("idx_sales_created", "sales", ("created_at",)),
    ("idx_sales_customer", "sales", ("customer_id",)),
    ("idx_sales_user", "sales", ("user_id",)),
    ("idx_sale_items_sale", "sale_items", ("sale_id",)),
    ("idx_sale_items_product", "sale_items", ("product_id",)),
    ("idx_stock_moves_product", "stock_moves", ("product_id", "created_at")),
    ("idx_stock_moves_created", "stock_moves", ("created_at",)),
    ("idx_purchases_supplier", "purchases", ("supplier_id", "created_at")),
    ("idx_purchase_items_purchase", "purchase_items", ("purchase_id",)),
    ("idx_purchase_items_product", "purchase_items", ("product_id",)),
    ("idx_customer_ledger_customer", "customer_ledger",
     ("customer_id", "created_at")),
    ("idx_customers_phone", "customers", ("phone",)),
    ("idx_debt_reminders_customer", "debt_reminders", ("customer_id",)),
    ("idx_debt_reminder_log_rem", "debt_reminder_log", ("reminder_id",)),
    ("idx_expenses_created", "expenses", ("created_at",)),
    ("idx_cash_moves_session", "cash_moves", ("session_id", "created_at")),
    ("idx_cash_sessions_status", "cash_sessions", ("status",)),
    ("idx_holds_created", "holds", ("created_at",)),
    ("idx_login_attempts_created", "login_attempts", ("created_at",)),
)


def _fn_0009(conn: sqlite3.Connection) -> None:
    """0009 — فهارس الجداول القديمة: تحقق من الأعمدة أولاً ثم الإنشاء
    والتحقق من الوجود. جدول غائب (قاعدة جديدة) → تخطٍّ بلا خطأ —
    الفهارس تُنشأ عند تشغيل0009 على قاعدة فيها جداول init_db."""
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    problems = []
    ready = []
    for name, tbl, cols in _IX_0009_TARGETS:
        if tbl not in tables:
            continue  # قاعدة جديدة — لا جداول للفهرسة
        have = {r[1] for r in conn.execute(f"PRAGMA table_info({tbl})")}
        missing = [c for c in cols if c not in have]
        if missing:
            problems.append(f"{tbl}: أعمدة ناقصة {','.join(missing)}")
        else:
            ready.append((name, tbl, cols))
    if problems:
        raise MigrationGateError(
            "بنية جداول قديمة ناقصة للفهرسة — أُوقف0009 (لا يُسجَّل ولا"
            " يُعدَّل أي جدول): " + " · ".join(problems))
    for st in _stmts(_IX_0009_SQL):
        # تنفيذ فهارس الجداول الموجودة فقط (قاعدة جديدة → تخطٍّ)
        if not any(f" ON {tbl}(" in st for _, tbl, _ in ready):
            continue
        conn.execute(st)
    for name, tbl, cols in ready:
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name=?",
            (name,)).fetchone()
        if row is None:
            raise MigrationGateError(f"{tbl}: الفهرس {name} غير موجود"
                                     " بعد الإنشاء")
        got = tuple(r[2] for r in conn.execute(f"PRAGMA index_info({name})"))
        if got != tuple(cols):
            raise MigrationGateError(
                f"{name}: أعمدة الفهرس {got} ≠ المتوقعة {tuple(cols)}")


if not any(m.version == "0009_indexes_legacy" for m in MIGRATIONS):
    register(Migration(
        version="0009_indexes_legacy",
        fn=_fn_0009,
        description="22 فهرساً على15 جدولاً قديماً (IF NOT EXISTS)"
                    " — تحقق من الأعمدة والوجود قبل/بعد",
    ))


# ---------- 0010_warehouse_backfill (آخر مرحلة · مؤجَّل) ----------

_BKF_0010_SQL = """-- داخل BEGIN IMMEDIATE (نفس الترتيب: أنشئ MAIN إن غاب → انسخ → تحقق → COMMIT)
INSERT OR IGNORE INTO warehouses (code, name, is_default, active, address, created_at)
VALUES ('MAIN', 'المخزن الرئيسي', 1, 1, '', :now);

INSERT INTO warehouse_stock (warehouse_id, product_id, qty, updated_at)
SELECT w.id, p.id, COALESCE(p.stock, 0), :now
FROM products p
CROSS JOIN (SELECT id FROM warehouses WHERE code='MAIN') w
WHERE NOT EXISTS (
  SELECT 1 FROM warehouse_stock s
  WHERE s.warehouse_id = w.id AND s.product_id = p.id
);"""


def _sync_ready() -> tuple[bool, str]:
    """شرط ترتيب §7.1/§7.2: المزامنة تسبق النقل — لا نقل بلا مرآة موصولة.

    الجاهزية = وجود وحدة warehouses.py بدالة sync_main_stock قابلة
    للاستدعاء + استدعاءات خطافات المرآة داخل database.py (§7.2).
    """
    try:
        import warehouses  # type: ignore  # noqa: F401
    except Exception as exc:
        return False, ("وحدة warehouses.py غير موجودة"
                       f" (sync_main_stock غير جاهزة: {type(exc).__name__})")
    fn = getattr(warehouses, "sync_main_stock", None)
    if not callable(fn):
        return False, "sync_main_stock غير معرّفة أو غير قابلة للاستدعاء"
    try:
        src = inspect.getsource(__import__("database"))
    except Exception as exc:
        return False, f"تعذّرت قراءة database.py ({type(exc).__name__})"
    if "sync_main_stock" not in src:
        return False, "خطافات المرآة غير موصولة في database.py (§7.2)"
    return True, ""


def _backfill_0010(conn: sqlite3.Connection) -> None:
    """النقل الفعلي (§6.2): نسخ COALESCE(stock,0) إلى MAIN ثم تحقق إلزامي
    منتجًا بمنتج بهامش 1e-6 — أي فشل ⇒ استثناء ⇒ ROLLBACK كامل (لا جزئية).

    · INSERT عادي مع WHERE NOT EXISTS على الأرصدة (ممنوع OR IGNORE هناك)
    · INSERT OR IGNORE مسموح فقط لصف MAIN الدفاعي
    · products.stock قراءة فقط — لا UPDATE/INSERT على products
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # قاعدة جديدة بلا جدول products = لا بيانات قديمة للنسخ (نفس تجاوز0000):
    # تُنفَّذ الجمل الدفاعية فقط ويُتخطّى نسخ الأرصدة والتحقق المنتجي.
    has_products = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='products'"
    ).fetchone() is not None
    for st in _stmts(_BKF_0010_SQL):
        if st.strip().upper().startswith("INSERT INTO WAREHOUSE_STOCK"):
            if "OR IGNORE" in st.upper():
                raise MigrationGateError(
                    "0010: INSERT OR IGNORE على الأرصدة ممنوع (شرط §6.2)")
            if not has_products:
                continue
        conn.execute(st, {"now": now})
    main = conn.execute(
        "SELECT id FROM warehouses WHERE code='MAIN'").fetchone()
    if not main:
        raise MigrationGateError("0010: المخزن MAIN مفقود بعد الإنشاء الدفاعي")
    if not has_products:
        return
    mismatch = conn.execute(
        "SELECT COUNT(*) FROM products p WHERE NOT EXISTS ("
        "  SELECT 1 FROM warehouse_stock s"
        "  WHERE s.warehouse_id = ? AND s.product_id = p.id"
        "    AND ABS(s.qty - COALESCE(p.stock, 0)) < 1e-6)",
        (main[0],)).fetchone()[0]
    if mismatch:
        raise MigrationGateError(
            f"فشل تحقق0010: {mismatch} منتج خارج هامش 1e-6 من products.stock"
            " — رُجع النقل كاملاً (لا جزئية)")


def _fn_0010(conn: sqlite3.Connection) -> None:
    """0010 — نقل الأرصدة إلى MAIN: مؤجَّل حتى جاهزية المزامنة (§7.1/§7.2).

    بدون جاهزية → MigrationDeferredError: المحرك لا يُسجِّل ولا يُعدّها
    خطأ بل يُعيد المحاولة لاحقاً (report["deferred"]).
    """
    ready, why = _sync_ready()
    if not ready:
        raise MigrationDeferredError(
            f"0010_warehouse_backfill مؤجَّل — {why} (شرط ترتيب: تفعيل"
            " sync_main_stock §7.1 وخطافات المرآة §7.2 يسبق النقل)"
        )
    _backfill_0010(conn)


if not any(m.version == "0010_warehouse_backfill" for m in MIGRATIONS):
    register(Migration(
        version="0010_warehouse_backfill",
        fn=_fn_0010,
        description="نقل COALESCE(stock,0) → MAIN + تحقق 1e-6 — مؤجَّل"
                    " حتى جاهزية sync_main_stock (لا نقل بلا مرآة)",
    ))
