# -*- coding: utf-8 -*-
"""حفظ payment_transactions — CRUD على جدول مستقل (تصميم0011 للمراجعة).

الالتزامات (المرحلة2):
· **لا تنفّذ Migration** — النص DDL أدناه هو **الصيغة المقترحة لـ0011**
  تُعرض للمراجعة؛ الاختبارات تبني قواعدها المعزولة بنفس هذا النص (fixture)
  وقواعد العملاء لا تُلمس إطلاقاً
· **لا استيراد database.py** — المخزن يفتح اتصالاته بمسار ملف ممرَّر له
  (عزل تام · اختبارات على SQLite معزولة)
· write-ahead: صف `pending` يُكتب **قبل** أي محاولة إرسال — الفشل في الكتابة
  يمنع العملية أصلاً (لا إرسال بلا سجل)
· الحقول الحساسة: لا PAN ولا CVV ولا تاريخ صلاحية — مراجع ومبالغ فقط
· القيود والفهارس مطابقة للـSQL المعروض أدناه:
  - UNIQUE idempotency_key (مفتاح التطبيق — نطاقه موثّق بنا)
  - transaction_id: **فهرس عادي غير فريد** (مراجعة M1 — نطاق تفرده عند
    المزوّد غير موثّق، والفهرس الفريد العالمي كان سيمنع أرقاماً مشروعة
    بين جهازين؛ التكرار يُستظهر استعلامياً عبر RECONCILIATION_QUERIES)
  - CHECK المبلغ/الحالة/المصادر + عدّادات غير سالبة + اتساق
    status↔confirmed_at وunknown↔sent/reconciliation_required (مراجعة M2)
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from datetime import datetime
from typing import Dict, List, Optional, Union

from .base import PaymentError

__all__ = ["StorageError", "PAYMENT_TRANSACTIONS_DDL",
           "PAYMENT_TRANSACTIONS_INDEXES", "RECONCILIATION_QUERIES",
           "PaymentStore", "create_table"]


class StorageError(PaymentError):
    """خطأ في حفظ/قراءة سجلات الدفع."""


#: ===== SQL المقترح لـMigration 0011_payment_transactions (للمراجعة فقط) =====
PAYMENT_TRANSACTIONS_DDL = """--0011_payment_transactions (مقترح — لا يُنفَّذ في هذه المرحلة)
CREATE TABLE IF NOT EXISTS payment_transactions (
  id                      INTEGER PRIMARY KEY,
  idempotency_key         TEXT UNIQUE NOT NULL
                          CHECK (length(trim(idempotency_key)) > 0),
  transaction_id          TEXT,
  terminal_id             TEXT NOT NULL DEFAULT '',
  adapter                 TEXT NOT NULL
                          CHECK (length(trim(adapter)) > 0),
  transport               TEXT NOT NULL DEFAULT '',
  source                  TEXT NOT NULL DEFAULT 'device'
                          CHECK (source IN ('device','manual')),
  invoice_no              TEXT,
  amount_minor            INTEGER NOT NULL CHECK (amount_minor > 0),
  currency                TEXT NOT NULL DEFAULT 'DZD'
                          CHECK (length(trim(currency)) > 0),
  local_ref               TEXT NOT NULL DEFAULT '',
  status                  TEXT NOT NULL
                          CHECK (status IN ('pending','approved','declined',
 'cancelled','timeout','error','unknown')),
  auth_code               TEXT NOT NULL DEFAULT '',
  error_code              TEXT NOT NULL DEFAULT '',
  message                 TEXT NOT NULL DEFAULT '',
  sent                    INTEGER NOT NULL DEFAULT 0
                          CHECK (sent IN (0,1)),
  attempt_count           INTEGER NOT NULL DEFAULT 0
                          CHECK (attempt_count >= 0),
  query_count             INTEGER NOT NULL DEFAULT 0
                          CHECK (query_count >= 0),
  reconciliation_required INTEGER NOT NULL DEFAULT 0
                          CHECK (reconciliation_required IN (0,1)),
  created_at              TEXT NOT NULL
                          CHECK (length(trim(created_at)) > 0),
  updated_at              TEXT NOT NULL
                          CHECK (length(trim(updated_at)) > 0),
  confirmed_at            TEXT
                          CHECK (confirmed_at IS NULL
                                 OR length(trim(confirmed_at)) > 0),
  -- مراجعة M2 — اتساق لا يمنع أي حالة تشغيلية صحيحة:
  --  · النهائية ↔ confirmed_at حاضر (والعكس) — كل مسارات الـmanager
  --    تضبطه عبر _finalize · CANCELLED بـsent=0 (إلغاء مؤكد) مسموح
  --  · UNKNOWN يتطلب sent=1 (محاولة وقعت فعلاً) وreconciliation_required=1
  --  · نصوص غير فارغة (قرار الاعتماد): idempotency_key · adapter ·
  --    currency · created_at · updated_at · confirmed_at إن حضر
  CHECK ((status IN ('approved','declined','cancelled'))
         = (confirmed_at IS NOT NULL)),
  CHECK (status <> 'unknown' OR sent = 1),
  CHECK (status <> 'unknown' OR reconciliation_required = 1)
);"""

PAYMENT_TRANSACTIONS_INDEXES = """-- فهارس0011 (مقترح — مراجعة M1)
-- transaction_id: فهرس عادي **غير فريد** — نطاق التفرد الحقيقي (لكل
-- جهاز/مزوّد) غير موثّق في وثائق رسمية بعد، والفهرس الفريد العالمي كان
-- سيمنع تكرار رقم مشروع بين جهازين. التكرار يُستظهر استعلامياً
-- (RECONCILIATION_QUERIES['duplicate_transaction_ids']) لا يُفرض قيداً.
-- idempotency_key يبقى UNIQUE (نطاقه موثّق: مفتاح تطبيقي يولّده النظام).
CREATE INDEX IF NOT EXISTS idx_ptx_txn
  ON payment_transactions(transaction_id);
CREATE INDEX IF NOT EXISTS idx_ptx_invoice
  ON payment_transactions(invoice_no);
CREATE INDEX IF NOT EXISTS idx_ptx_status
  ON payment_transactions(status, created_at);"""

#: ===== استعلامات التسوية (M3) — مطابقة لحالة الجدول في0011 =====
RECONCILIATION_QUERIES: Dict[str, str] = {
    #1) APPROVED غير مرتبطة بفواتير (لربطها لاحقاً)
    "approved_unlinked":
        "SELECT * FROM payment_transactions"
        " WHERE status='approved' AND (invoice_no IS NULL OR invoice_no='')"
        " ORDER BY id",
    #2) UNKNOWN المتطلبة تسوية (قائمة العمل اليدوي)
    "reconciliation_required":
        "SELECT * FROM payment_transactions"
        " WHERE status='unknown' AND reconciliation_required=1"
        " ORDER BY id",
    #3) PENDING المتبقية بعد إعادة التشغيل — يُقرأ sent في الصف:
    #    sent=0 لم يبدأ إرساله (إعادة مسموحة) · sent=1 كان قيد الإرسال
    #    عند الانقطاع (استعلام أولاً — إعادة ممنوعة)
    "pending_after_restart":
        "SELECT * FROM payment_transactions WHERE status='pending'"
        " ORDER BY id",
    #4) يمكن استعلام حالتها من الجهاز: محاولة وصلت فعلاً (sent=1) وحالتها
    #    غير حاسمة — شرط دعم الاستعلام نفسه يُفحص في التطبيق
    #    (capabilities.query_status → UnsupportedOperationError)
    "queryable_from_device":
        "SELECT * FROM payment_transactions"
        " WHERE status NOT IN ('approved','declined','cancelled') AND sent=1"
        " ORDER BY id",
    #5) (M1) تكرار transaction_id — تقريري فقط: يُعرض للتحقق اليدوي مع
    #    سياق adapter/terminal_id في الصفوف — لا يمنع أي كتابة
    "duplicate_transaction_ids":
        "SELECT transaction_id, COUNT(*) AS n,"
        " GROUP_CONCAT(idempotency_key) AS keys"
        " FROM payment_transactions"
        " WHERE transaction_id IS NOT NULL AND transaction_id != ''"
        " GROUP BY transaction_id HAVING COUNT(*) > 1",
}

def _statements() -> List[str]:
    """تفكيك آمن: تُزال سطور التعليقات أولاً (لا سقوط أول عبارة)."""
    text = PAYMENT_TRANSACTIONS_DDL + "\n" + PAYMENT_TRANSACTIONS_INDEXES
    clean = "\n".join(ln for ln in text.splitlines()
                       if not ln.strip().startswith("--"))
    return [s.strip() for s in clean.split(";") if s.strip()]


def create_table(conn: sqlite3.Connection) -> None:
    """بناء الجدول والفهارس على **قاعدة معزولة** (لاختبارات/بعد اعتماد0011).

    تُستدعى صراحةً فقط — لا استدعاء ضمني من أي عملية دفع.
    """
    for st in _statements():
        conn.execute(st)
    conn.commit()


class PaymentStore:
    """CRUD لجدول payment_transactions — اتصاله من مسار ملف (بلا database.py)."""

    def __init__(self, path: Union[str, Path]):
        self.path = str(path)

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=8000")
        return conn

    def _require_table(self, conn: sqlite3.Connection) -> None:
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name='payment_transactions'").fetchone()
        if row is None:
            raise StorageError(
                "جدول payment_transactions مفقود — التصميم0011 معروض "
                "للمراجعة ولم يُعتمد بعد (لا يُنفَّذ أي Migration هنا)")

    # —— write-ahead: يُكتب قبل أي إرسال ——
    def save_write_ahead(self, session) -> None:
        """INSERT للجلسة (pending) — الفشل يرفع StorageError ويمنع الإرسال."""
        conn = self._conn()
        try:
            self._require_table(conn)
            r = session.result
            conn.execute(
                """INSERT INTO payment_transactions
                   (idempotency_key, transaction_id, terminal_id, adapter,
                    transport, source, invoice_no, amount_minor, currency,
                    local_ref, status, auth_code, error_code, message,
                    sent, attempt_count, query_count, reconciliation_required,
                    created_at, updated_at, confirmed_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (session.idempotency_key,
                 (r.transaction_id if r else ""),
                 (r.terminal_id if r else ""),
                 session.adapter_id,
                 "",  # transport — يُملأ عند ربط الإعدادات (المرحلة3)
                 session.source,
                 session.invoice_no,
                 session.request.amount_minor, session.request.currency,
                 session.request.local_ref,
                 session.status.value,
                 (r.auth_code if r else ""), (r.error_code if r else ""),
                 session.message,
                 1 if session.sent else 0, session.attempt_count,
                 session.query_count,
                 1 if session.reconciliation_required else 0,
                 session.created_at, session.updated_at,
                 session.confirmed_at))
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise StorageError(
                f"قيود الجدول رُفضت عند write-ahead: {exc}") from exc
        except sqlite3.Error as exc:
            raise StorageError(f"فشل حفظ write-ahead: {exc}") from exc
        finally:
            conn.close()

    # —— تحديث حالة الجلسة ——
    def update(self, session) -> None:
        """UPDATE بالكامل حسب idempotency_key — صف مفقود = StorageError."""
        conn = self._conn()
        try:
            self._require_table(conn)
            r = session.result
            cur = conn.execute(
                """UPDATE payment_transactions SET
                     transaction_id=?, status=?, auth_code=?, error_code=?,
                     message=?, sent=?, attempt_count=?, query_count=?,
                     reconciliation_required=?, invoice_no=?, updated_at=?,
                     confirmed_at=?
                   WHERE idempotency_key=?""",
                ((r.transaction_id if r else ""),
                 session.status.value,
                 (r.auth_code if r else ""), (r.error_code if r else ""),
                 session.message,
                 1 if session.sent else 0, session.attempt_count,
                 session.query_count,
                 1 if session.reconciliation_required else 0,
                 session.invoice_no, session.updated_at,
                 session.confirmed_at,
                 session.idempotency_key))
            if cur.rowcount != 1:
                raise StorageError(
                    f"لا صف للتحديث: {session.idempotency_key}")
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise StorageError(f"قيود الجدول رُفضت عند التحديث: {exc}") from exc
        except sqlite3.Error as exc:
            raise StorageError(f"فشل تحديث السجل: {exc}") from exc
        finally:
            conn.close()

    # —— قراءات ——
    def get(self, idempotency_key: str) -> Optional[dict]:
        conn = self._conn()
        try:
            self._require_table(conn)
            row = conn.execute(
                "SELECT * FROM payment_transactions WHERE idempotency_key=?",
                (idempotency_key,)).fetchone()
            return dict(row) if row is not None else None
        finally:
            conn.close()

    def list_non_final(self) -> List[dict]:
        """غير المنتهية — للاستعلام/التسوية بعد إعادة التشغيل."""
        conn = self._conn()
        try:
            self._require_table(conn)
            rows = conn.execute(
                """SELECT * FROM payment_transactions
                   WHERE status NOT IN ('approved','declined','cancelled')
                   ORDER BY id""").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def list_approved_unlinked(self) -> List[dict]:
        """APPROVED بلا فاتورة مرتبطة — تُربط لاحقاً (المتطلب13).

        هذه عمليات **منتهية** (موثقة) لكنها غير مرتبطة: لا إعادة إرسال
        ولا حذف — مجرّد ربط يدوي بالفاتورة الصحيحة.
        """
        conn = self._conn()
        try:
            self._require_table(conn)
            rows = conn.execute(
                """SELECT * FROM payment_transactions
                   WHERE status='approved'
                     AND (invoice_no IS NULL OR invoice_no='')
                   ORDER BY id""").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def list_recovery(self) -> List[dict]:
        """كل ما يحتاج تدخلاً بعد الانهيار — غير منتهية + approved-unlinked.

        الاسترداد **قراءة فقط**: لا إعادة إرسال، لا تعديل. كل صف مُعرَّف
        بحقل `recovery_group` = 'non_final' | 'approved_unlinked' ليُعرض
        بوضوح:
        · non_final: pending/timeout/error/unknown — استعلم أو سجّل تسوية
        · approved_unlinked: موافقة موثقة بلا فاتورة — راجع الفاتورة
          الصحيحة وسَجِّل الربط (ربط لاحق، لا إعادة دفع).
        """
        conn = self._conn()
        try:
            self._require_table(conn)
            rows = conn.execute(
                """SELECT *, 'non_final' AS recovery_group
                   FROM payment_transactions
                   WHERE status NOT IN ('approved','declined','cancelled')
                   ORDER BY id""").fetchall()
            out = [dict(r) for r in rows]
            rows2 = conn.execute(
                """SELECT *, 'approved_unlinked' AS recovery_group
                   FROM payment_transactions
                   WHERE status='approved'
                     AND (invoice_no IS NULL OR invoice_no='')
                   ORDER BY id""").fetchall()
            out += [dict(r) for r in rows2]
            return out
        finally:
            conn.close()

    def rows(self) -> List[dict]:
        conn = self._conn()
        try:
            self._require_table(conn)
            return [dict(r) for r in conn.execute(
                "SELECT * FROM payment_transactions ORDER BY id").fetchall()]
        finally:
            conn.close()

    # —— ربط الفواتير (المطابقة — المتطلب13) ——
    def link_invoice(self, idempotency_key: str, invoice_no: str) -> None:
        if not invoice_no or not str(invoice_no).strip():
            raise StorageError("invoice_no إلزامي للربط")
        conn = self._conn()
        try:
            self._require_table(conn)
            now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cur = conn.execute(
                """UPDATE payment_transactions SET invoice_no=?, updated_at=?
                   WHERE idempotency_key=?""",
                (str(invoice_no), now, idempotency_key))
            if cur.rowcount != 1:
                raise StorageError(
                    f"لا عملية بالمفتاح للربط: {idempotency_key}")
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise StorageError(f"فشل الربط: {exc}") from exc
        finally:
            conn.close()
