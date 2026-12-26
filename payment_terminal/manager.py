# -*- coding: utf-8 -*-
"""TerminalManager — إدارة العملية: write-ahead · دلالات sent المحافظة · استعلام · تسوية.

تصحيحات مراجعة المرحلة2:
1) **UNKNOWN لا CANCELLED**: عملية مجهولة النتيجة بعد محاولة إرسال تصبح
   UNKNOWN وتُعلَّم reconciliation_required — ولا تُحوَّل إلى CANCELLED
   بمجرد قرار المشغّل (CANCELLED = إثبات عدم الإرسال أو تأكيد الجهاز).
2) **sent محافظ**: بمجرد بدء محاولة الكتابة (قبل استدعاء adapter.purchase)
   تُعتبر العملية «محتملة الإرسال» — استثناء send وحده ليس دليلاً على عدم
   الإرسال (إرسال جزئي عبر TCP/Serial ممكن). sent=False فقط بـ:
   (أ) فشل connect() — لم يوجد اتصال أصلاً (إثبات بالبنية)
   (ب) ConnectionFailedError(pre_write=True) — إثبات صريح من الـAdapter
   أنه لم يبدأ أي كتابة. غير ذلك → UNKNOWN و**ممنوع إعادة الإرسال**.

الحفظ (المرحلة2): store اختياري — write-ahead عبر PaymentStore قبل أي
إرسال؛ الفشل في الحفظ يمنع العملية. بلا store = سلوك المرحلة1 (ذاكرة فقط).
"""
from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Dict, List, Optional

from . import registry
from .base import (
    AdapterNotAvailableError,
    BaseTerminalAdapter,
    ConnectionFailedError,
    ConcurrencyError,
    FINAL_STATES,
    PAYMENT_SOURCES,
    PaymentError,
    PaymentRequest,
    PaymentResult,
    PaymentStatus,
    RetryRequiresQueryError,
    TransportError,
    UnsupportedOperationError,
)
from .manual import validate_manual_decision

if TYPE_CHECKING:  # استيراد نوع فقط — لا دورة
    from .storage import PaymentStore

__all__ = ["PaymentSession", "TerminalManager", "new_idempotency_key"]


def new_idempotency_key() -> str:
    """مفتاح تفريد محلي — يُولَّد قبل أي إرسال ويُسجَّل قبله."""
    return uuid.uuid4().hex


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _same_intent(a: PaymentRequest, b: PaymentRequest) -> bool:
    """نية الدفع = مبلغ + عملة + مرجع محلي (timeout تفاصيل نقل لا نية)."""
    return (a.amount_minor == b.amount_minor
            and a.currency == b.currency
            and a.local_ref == b.local_ref)


@dataclass
class PaymentSession:
    """جلسة دفع — الحقول الإلزامية أولاً."""
    idempotency_key: str
    request: PaymentRequest
    status: PaymentStatus
    adapter_id: str = ""
    source: str = "device"           # 'device' (جهاز) أو 'manual' (يدوي)
    result: Optional[PaymentResult] = None
    sent: bool = False            # محتملة الإرسال؟ (محفوظ — راجع قواعد(sent)
    attempt_count: int = 0
    query_count: int = 0
    replay_count: int = 0         # في الذاكرة فقط (لا يُحفظ)
    reconciliation_required: bool = False  # تتطلب تسوية (UNKNOWN)
    invoice_no: Optional[str] = None
    retryable: bool = False       # إعادة مسموحة فقط إن sent=False
    message: str = ""
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    confirmed_at: Optional[str] = None  # لحظة التأكيد الموثوق (حالة نهائية)

    @property
    def is_final(self) -> bool:
        return self.status in FINAL_STATES

    def _touch(self) -> None:
        self.updated_at = _now()

    def _finalize(self) -> None:
        self.confirmed_at = self.confirmed_at or _now()
        self.retryable = False
        self.reconciliation_required = False


class TerminalManager:
    """مدير الجهاز: منطق العملية الواحدة + الحماية من التكرار والتزامن."""

    def __init__(self, adapter: BaseTerminalAdapter,
                 allow_non_production: bool = False,
                 store: Optional["PaymentStore"] = None):
        if not isinstance(adapter, BaseTerminalAdapter):
            raise TypeError(f"adapter يجب أن يكون BaseTerminalAdapter: {adapter!r}")
        if not adapter.production_safe and not allow_non_production:
            raise AdapterNotAvailableError(
                f"{adapter.adapter_id}: جهاز غير آمن للإنتاج "
                "(وضع الاختبار فقط) — رُفض، فعّل allow_non_production للتجارب")
        if getattr(adapter, "payment_source", None) not in PAYMENT_SOURCES:
            raise ValueError(
                f"payment_source غير صالح على {adapter.adapter_id!r}: "
                f"{getattr(adapter, 'payment_source', None)!r} — "
                f"المسموح حصراً: {PAYMENT_SOURCES}")
        self._adapter = adapter
        self._lock = threading.Lock()
        self._sessions: Dict[str, PaymentSession] = {}
        self._store = store          # PaymentStore | None (اختياري)

    # —— منشئات ——
    @classmethod
    def from_registry(cls, adapter_id: str, *,
                      allow_non_production: bool = False,
                      store: Optional["PaymentStore"] = None,
                      **config) -> "TerminalManager":
        adapter = registry.create(adapter_id, **config)
        return cls(adapter, allow_non_production=allow_non_production,
                   store=store)

    @property
    def adapter(self) -> BaseTerminalAdapter:
        return self._adapter

    # —— البحث: ذاكرة ← مخزن (استعادة بعد إعادة التشغيل) ——
    def _find(self, key: str) -> Optional[PaymentSession]:
        s = self._sessions.get(key)
        if s is not None:
            return s
        if self._store is not None:
            row = self._store.get(key)
            if row is not None:
                s = self._session_from_row(row)
                self._sessions[key] = s
                return s
        return None

    @staticmethod
    def _session_from_row(row: dict) -> PaymentSession:
        try:
            status = PaymentStatus(row["status"])
        except ValueError as exc:
            raise PaymentError(
                f"حالة مخزَّنة غير معروفة في0011: {row['status']!r}") from exc
        req = PaymentRequest(
            amount_minor=int(row["amount_minor"]),
            idempotency_key=row["idempotency_key"],
            currency=row["currency"] or "DZD",
            local_ref=row["local_ref"] or "")
        result = None
        if status in FINAL_STATES:
            result = PaymentResult(
                status=status,
                transaction_id=row["transaction_id"] or "",
                auth_code=row["auth_code"] or "",
                error_code=row["error_code"] or "",
                message=row["message"] or "")
        return PaymentSession(
            idempotency_key=row["idempotency_key"],
            request=req,
            status=status,
            adapter_id=row["adapter"] or "",
            source=row["source"] or "device",
            result=result,
            sent=bool(row["sent"]),
            attempt_count=int(row["attempt_count"]),
            query_count=int(row["query_count"]),
            reconciliation_required=bool(row["reconciliation_required"]),
            invoice_no=row["invoice_no"],
            message=row["message"] or "",
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            confirmed_at=row["confirmed_at"])

    def get(self, idempotency_key: str) -> Optional[PaymentSession]:
        return self._find(idempotency_key)

    def sessions(self) -> List[PaymentSession]:
        return list(self._sessions.values())

    def _persist(self, session: PaymentSession) -> None:
        if self._store is not None:
            self._store.update(session)   # يرفع StorageError — لا إخفاء

    # —— عملية الدفع ——
    def purchase(self, request: PaymentRequest) -> PaymentSession:
        if not self._lock.acquire(blocking=False):
            raise ConcurrencyError(
                "الجهاز مشغول بعملية أخرى — لا توجد معاملة متزامنة (أعد لاحقاً)")
        try:
            return self._purchase_locked(request)
        finally:
            self._lock.release()

    def _purchase_locked(self, request: PaymentRequest) -> PaymentSession:
        key = request.idempotency_key
        existing = self._find(key)

        if existing is not None:
            #1) المفتاح لكل نية دفع واحدة — طلب مختلف = خطأ بوضوح
            if not _same_intent(existing.request, request):
                raise PaymentError(
                    "idempotency_key مستخدم لطلب مختلف (مبلغ/عملة/مرجع) — "
                    "المفتاح لكل نية دفع واحدة فقط")
            #2) منتهٍ → إعادة تقديم بلا أي استدعاء للجهاز (idempotent)
            if existing.is_final:
                existing.replay_count += 1
                existing.message = existing.message or "إعادة تقديم لعملية منتهية"
                return existing
            #3) محتملة الإرسال وحالتها غير حاسمة → ممنوع إعادة الإرسال
            #   (يشمل UNKNOWN/TIMEOUT/ERROR/PENDING المعلَّقة — تصحيح2)
            if existing.sent:
                raise RetryRequiresQueryError(
                    f"العملية {key} محتملة الإرسال وحالتها "
                    f"{existing.status.value} غير حاسمة — استعلم عن حالتها "
                    "أو سجّل تسوية (لا إعادة إرسال قبل ذلك)")
            #4) أُثبت عدم الإرسال (sent=False) → إعادة مسموحة بنفس المفتاح
            session = existing
            session.status = PaymentStatus.PENDING
            session.message = ""
        else:
            # write-ahead: السجل يُكتب قبل أي اتصال — فشل الحفظ = لا عملية
            session = PaymentSession(
                idempotency_key=key, request=request,
                status=PaymentStatus.PENDING,
                adapter_id=self._adapter.adapter_id,
                source=self._adapter.payment_source)   # مستقل عن النقل
            if self._store is not None:
                self._store.save_write_ahead(session)   # يرفع StorageError
            self._sessions[key] = session

        # فتح الاتصال — أي فشل هنا = إثبات بالبنية (لم يُفتح اتصال أصلاً)
        try:
            if not self._adapter.is_connected():
                self._adapter.connect()
        except Exception as exc:
            session.status = PaymentStatus.ERROR
            session.sent = False
            session.retryable = True
            session.message = "فشل الاتصال قبل الإرسال"
            session._touch()
            self._persist(session)
            return session

        # ===== محاولة التنفيذ =====
        # writes_to_device=True (جهاز): حفظ «بدأ الإرسال» **قبل** استدعاء
        #   الجهاز — أي انهيار بعده يُسجَّل sent=1 فيمنع إعادة الإرسال
        #   (تصحيح2) · writes_to_device=False (يدوي): لا بايت يغادر إطلاقاً
        #   → لا تُعلَّم sent ولا ينشأ UNKNOWN أبداً
        writes = self._adapter.writes_to_device
        session.attempt_count += 1
        if writes:
            session.sent = True
            try:
                self._persist(session)
            except Exception:
                session.sent = False
                session.attempt_count -= 1
                raise                  # لم يُستدعَ الجهاز بعد — صادق

        def _record_failure(exc: BaseException, kind: str = "") -> PaymentSession:
            """تصنيف الفشل: إثبات عدم الإرسال → ERROR قابلة لإعادة ·
            غموض (جهاز بعد بدء الكتابة) → UNKNOWN + تسوية."""
            pre_write = (not writes) or (
                isinstance(exc, ConnectionFailedError) and exc.pre_write)
            if pre_write:
                session.sent = False
                session.status = PaymentStatus.ERROR
                session.retryable = True
                suffix = f" ({kind})" if kind else ""
                session.message = f"فشل قبل أي إرسال{suffix}"
            else:
                session.status = PaymentStatus.UNKNOWN
                session.reconciliation_required = True
                session.retryable = False
                suffix = f" ({kind})" if kind else ""
                session.message = f"نتيجة مجهولة{suffix}"
            session._touch()
            self._persist(session)
            return session

        try:
            result = self._adapter.purchase(request)
        except ConnectionFailedError as exc:
            return _record_failure(exc)
        except TimeoutError as exc:
            return _record_failure(exc, "مهلة")
        except TransportError as exc:
            return _record_failure(exc, "اتصال")
        except PaymentError as exc:
            return _record_failure(exc)
        except Exception as exc:                     # لا يُخفى أي خطأ
            return _record_failure(exc, type(exc).__name__)

        # الحالة حصراً من نتيجة Adapter — TIMEOUT/ERROR المُعادَلة = تصريح
        # موثوق من الجهاز (لا استنتاج من استثناءات)
        session.status = result.status
        session.result = result
        session.message = result.message
        session.retryable = False
        if result.status in FINAL_STATES:
            session._finalize()
        session._touch()
        self._persist(session)
        return session

    # —— الاستعلام (الطريق الوحيد قبل أي إعادة) ——
    def query(self, idempotency_key: str) -> PaymentSession:
        if not self._lock.acquire(blocking=False):
            raise ConcurrencyError("الجهاز مشغول بعملية أخرى")
        try:
            session = self._find(idempotency_key)
            if session is None:
                raise PaymentError(f"لا عملية بالمفتاح: {idempotency_key}")
            if session.is_final:
                return session
            if not self._adapter.get_capabilities().query_status:
                # استعلام غير مدعوم → تتطلب تسوية (لا قرار يدوي بحالة)
                session.reconciliation_required = True
                session.message = "الجهاز لا يدعم الاستعلام — تتطلب تسوية"
                session._touch()
                self._persist(session)
                raise UnsupportedOperationError(session.message)
            session.query_count += 1
            try:
                result = self._adapter.query_status(idempotency_key)
            except (TimeoutError, TransportError, PaymentError) as exc:
                session.message = "استعلام فاشل — تتطلب تسوية"
                session._touch()
                self._persist(session)
                return session
            if result.status in FINAL_STATES:
                session.status = result.status
                session.result = result
                session.message = result.message
                session.reconciliation_required = False
                session._finalize()
                session._touch()
                self._persist(session)
            else:
                session.message = result.message or session.message
                session._touch()
                self._persist(session)
            return session
        finally:
            self._lock.release()

    # —— قرار يدوي **محتفظ به** (استمرارية · مراجعة3A) ——
    def register_manual_decision(self, idempotency_key: str,
                                 status: PaymentStatus, *,
                                 auth_code: str = "",
                                 message: str = "") -> PaymentSession:
        """تسجيل قرار يدوي **مع الحفظ الدائم** في صف0011.

        تصحيح استمرارية القرار (مراجعة3A): register_decision على الـadapter
        وحده ذاكرة الجلسة — انقطاع البرنامج يفقد مرجع التفويض. هنا:
        1) تحقق مشترك (قيود القرار) + لا تعارض مع ذاكرة الـadapter
        2) تعيين النتيجة النهائية على الجلسة و**حفظها في المتجر أولاً**
           (الصف النهائي = الالتزام الدائم — أي انقطاع بعده لا يضيّع شيئاً)
        3) تسجيل في ذاكرة الـadapter (لاستعلام داخل الجلسة الحالية فقط)

        بعد الحفظ: إعادة أي شراء = replay بلا استدعاء (لا تحصيل مزدوج) ·
        لا تتحول إلى CANCELLED إطلاقاً · مرجع التفويض يبقى بعد إعادة التشغيل.
        بلا متجر = حفظ مدى الجلسة فقط (سلوك بلا store كما في كل النواة).
        """
        if self._adapter.payment_source != "manual":
            raise PaymentError(
                "القرارات اليدوية متاحة لـ adapters بـ "
                "payment_source='manual' فقط")
        auth, msg = validate_manual_decision(
            idempotency_key, status, auth_code, message)
        if not self._lock.acquire(blocking=False):
            raise ConcurrencyError("الجهاز مشغول بعملية أخرى")
        try:
            session = self._find(idempotency_key)
            if session is None:
                raise PaymentError(
                    f"لا عملية بالمفتاح: {idempotency_key} — سجّل العملية "
                    "(write-ahead) قبل قرارها")
            if session.is_final:
                raise PaymentError(
                    f"العملية منتهية أصلاً ({session.status.value}) — "
                    "لا تغيير")
            # تعارض مع ذاكرة الـadapter (تسجيل مباشر مسبق) — قبل الكتابة
            peek = getattr(self._adapter, "peek_decision", None)
            if callable(peek):
                existing = peek(idempotency_key)
                if existing is not None and (
                        existing.status != status
                        or existing.auth_code != auth
                        or existing.message != msg):
                    raise ValueError(
                        "قرار مسجَّل مسبقاً لهذه العملية ولا يُغيَّر")
            session.status = status
            session.result = PaymentResult(
                status=status, auth_code=auth, message=msg,
                occurred_at=_now())
            session.message = msg
            session._finalize()          # confirmed_at + بلا إعادة
            session._touch()
            self._persist(session)       # **الالتزام الدائم — قبل الذاكرة**
            register = getattr(self._adapter, "register_decision", None)
            if callable(register):
                register(idempotency_key, status, auth_code=auth,
                         message=msg)
            return session
        finally:
            self._lock.release()

    # —— قرار يدوي ——
    #   UNKNOWN (الافتراضي): علامة «تتطلب تسوية» لعملية مجهولة النتيجة
    #   CANCELLED: فقط بإثبات عدم الإرسال (sent=False) — إلغاء مؤكد
    #   APPROVED/DECLINED: مرفوضة هنا (تأكيد جهاز/بنك فقط — manual.py لاحقاً)
    def resolve_manual(self, idempotency_key: str,
                       status: PaymentStatus = PaymentStatus.UNKNOWN,
                       message: str = "قرار يدوي") -> PaymentSession:
        if status in (PaymentStatus.APPROVED, PaymentStatus.DECLINED):
            raise ValueError(
                "القبول/الرفض لا يأتيان بقرار المشغّل — تأكيد الجهاز/البنك "
                "فقط (manual.py في المرحلة3 بمرجع تفويض)")
        if status not in (PaymentStatus.UNKNOWN, PaymentStatus.CANCELLED):
            raise ValueError(
                "resolve_manual يقبل UNKNOWN (تسوية) أو CANCELLED (بإثبات "
                "عدم الإرسال) فقط")
        if not self._lock.acquire(blocking=False):
            raise ConcurrencyError("الجهاز مشغول بعملية أخرى")
        try:
            session = self._find(idempotency_key)
            if session is None:
                raise PaymentError(f"لا عملية بالمفتاح: {idempotency_key}")
            if session.is_final:
                raise PaymentError(
                    f"العملية منتهية أصلاً ({session.status.value}) — لا تغيير")
            if status is PaymentStatus.CANCELLED:
                if session.sent:
                    raise ValueError(
                        "لا يجوز تحويل عملية مجهولة النتيجة إلى CANCELLED "
                        "بمجرد قرار المشغّل — استعلم عن حالتها أو سجّلها "
                        "UNKNOWN (تتطلب تسوية)")
                # مثبت عدم الإرسال → إلغاء مؤكد
                session.status = PaymentStatus.CANCELLED
                session._finalize()
            else:  # UNKNOWN
                if not session.sent:
                    raise ValueError(
                        "عملية مثبت عدم إرسالها لا تتطلب تسوية — "
                        "استخدم CANCELLED للإلغاء المؤكد")
                session.status = PaymentStatus.UNKNOWN
                session.reconciliation_required = True
                session.retryable = False
            session.result = PaymentResult(
                status=session.status, message=message, occurred_at=_now())
            session.message = message
            session._touch()
            self._persist(session)
            return session
        finally:
            self._lock.release()

    # —— ربط الفاتورة (المطابقة — المتطلب13) ——
    def link_invoice(self, idempotency_key: str, invoice_no: str) -> None:
        session = self._find(idempotency_key)
        if session is None:
            raise PaymentError(f"لا عملية بالمفتاح: {idempotency_key}")
        if session.status is not PaymentStatus.APPROVED:
            raise PaymentError(
                f"الربط لعمليات APPROVED فقط — الحالة {session.status.value}")
        if not (invoice_no or "").strip():
            raise PaymentError("invoice_no إلزامي للربط")
        # الربط قابل للتصحيح: ربط مكرر بنفس الفاتورة هو إعادة عرض آمنة
        # (لا تكرار)، وتعديله لاحقاً يُسجل الفاتورة النهائية (المطابقة).
        if self._store is not None:
            self._store.link_invoice(idempotency_key, invoice_no)  # أولاً (DB)
        session.invoice_no = invoice_no
        session._touch()

    # —— إدارة الاتصال ——
    def connect(self) -> None:
        if not self._lock.acquire(blocking=False):
            raise ConcurrencyError("الجهاز مشغول بعملية أخرى")
        try:
            if not self._adapter.is_connected():
                self._adapter.connect()
        finally:
            self._lock.release()

    def disconnect(self) -> None:
        with self._lock:
            self._adapter.disconnect()
