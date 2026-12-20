"""محرّك الترحيل الآمن لقاعدة بيانات ALASIL POS — المرحلة3، الخطوة1 (المحرّك فقط).

التصميم المرجعي: docs/ERP_2.0_DATABASE_DESIGN.md §6.
ما ينفَّذه هذا الملف الآن:
  · Migration Registry + سجلّي التحكم: schema_migrations / migration_errors
  · checksum (sha256) لكل ترحيل + رفض إعادة تنفيذ ترحيل مطبَّق معدَّل
  · منع التكرار (الإصدارات المسجَّلة تُتخطى)
  · BEGIN IMMEDIATE لكل ترحيل + تنفيذ الجمل جملة-جملة (لا executescript — G1)
  · نسخة احتياطية عبر SQLite Backup API + integrity_check قبل أول ترحيل معلَّق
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
    """تنفيذ الترحيلات المعلَّقة بالترتيب — التقرير: applied / skipped / backup.

    التدفّق (§6.1): جداول تحكم (autocommit) ← فحص checksums ← نسخة احتياطية
    ← لكل ترحيل: BEGIN IMMEDIATE ← تنفيذ ← INSERT السجل داخل Tx ← COMMIT
    ← عند الفشل: ROLLBACK ← اتصال مستقل يسجّل الخطأ ← إيقاف فوري.
    """
    items = list(MIGRATIONS if migrations is None else migrations)
    versions = [m.version for m in items]
    if len(set(versions)) != len(versions):
        raise ValueError("إصدارات مكررة في قائمة الترحيلات")

    report: dict = {"applied": [], "skipped": [], "backup": None}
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

        #3) نسخة احتياطية قبل أول ترحيل معلَّق (شرط5.3/5.4)
        report["backup"] = str(backup_before_migration(db_path))

        #4) التنفيذ بالترتيب
        for m in pending:
            t0 = time.time()
            try:
                conn.execute(BEGIN_SQL)
                if m.fn is not None:
                    m.fn(conn)
                else:
                    for st in m.statements():
                        conn.execute(st)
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
# DDL مطابق حرفياً لـ§6.1/§6.2 المعتمد.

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

if not any(m.version == "0002_warehouse_stock" for m in MIGRATIONS):
    register(Migration(
        version="0002_warehouse_stock",
        sql=_WHS_0002_SQL,
        description="جدول warehouse_stock + الفهرسان — بنية فقط (بلا نقل بيانات)",
    ))
