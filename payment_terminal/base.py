# -*- coding: utf-8 -*-
"""النواة الموحدة لأجهزة الدفع الإلكتروني (TPE) — الأنواع والعقد المجرد.

المبادئ (معتمدة في مراجعة التصميم):
· PaymentRequest يستخدم amount_minor: int (وحدات صغرى — سنتيم) لا float
· ترتيب الـDataclass: الحقول الإلزامية (بلا افتراض) قبل الحقول الافتراضية
· لا حقول بطاقة إطلاقاً في أي نوع (PCI DSS بالتصميم): لا PAN/CVV/تاريخ صلاحية
· إرسال idempotency_key وحده **ليس** ضماناً ضد الخصم المزدوج — الحماية الحقيقية:
  سجل مسبق (write-ahead) + استعلام الحالة قبل أي إعادة + عدم إعادة الإرسال
  إلا بقرار يدوي — ودعم الجهاز الرسمياً يُعلن في Capabilities.supports_idempotency
· لا Qt ولا قواعد بيانات — النواة تُختبر بلا واجهة ولا SQLite
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum

__all__ = [
    "PaymentStatus", "FINAL_STATES", "NON_FINAL_STATES",
    "PAYMENT_SOURCES",
    "PaymentRequest", "PaymentResult", "Capabilities",
    "PaymentError", "TransportError", "ConnectionFailedError",
    "ConcurrencyError", "RetryRequiresQueryError",
    "UnsupportedOperationError", "AdapterNotAvailableError",
    "BaseTerminalAdapter",
]


class PaymentStatus(Enum):
    """حالات العملية — قيم ثابتة للتخزين (جدول0011).

    UNKNOWN أُضيف في المرحلة2: نتيجة مجهولة بعد محاولة إرسال فعلية —
    قد يكون تم الخصم ودون تأكيد — تتطلب تسوية (reconciliation) ولا تُحوَّل
    إلى CANCELLED بمجرد قرار المشغّل.
    """
    PENDING = "pending"        # سُجِّل مسبقاً — لم تبدأ محاولة إرسال
    APPROVED = "approved"      # تأكيد موثوق من الجهاز/البنك فقط
    DECLINED = "declined"      # رفض صريح
    CANCELLED = "cancelled"    # إلغاء مؤكد (تأكيد الجهاز أو إثبات عدم الإرسال)
    TIMEOUT = "timeout"        # انتهت مهلة عادَها الجهاز بتصريح عدم المعالجة
    ERROR = "error"            # خطأ مُعلن قبل أي إرسال (إثبات عدم الإرسال)
    UNKNOWN = "unknown"        # نتيجة مجهولة بعد محاولة إرسال — تتطلب تسوية


#: حالات نهائية لا تُغيَّر بعد بلوغها
FINAL_STATES = frozenset({
    PaymentStatus.APPROVED, PaymentStatus.DECLINED, PaymentStatus.CANCELLED,
})
#: حالات غير نهائية — لا إعادة إرسال قبل استعلام أو تسوية
NON_FINAL_STATES = frozenset({
    PaymentStatus.PENDING, PaymentStatus.TIMEOUT,
    PaymentStatus.ERROR, PaymentStatus.UNKNOWN,
})

#: مصادر الدفع — قيم محددة فقط (فصل المصدر عن النقل · مراجعة3A):
#: 'device' = تأكيد عبر عقد جهاز/بروتوكول · 'manual' = قرار مشغّل بشري
PAYMENT_SOURCES = ("device", "manual")


@dataclass(frozen=True)
class Capabilities:
    """قدرات الجهاز المعلَنة رسمياً — لا افتراضات غير موثَّقة."""
    query_status: bool = False       # دعم الاستعلام عن حالة عملية سابقة
    cancel: bool = False             # دعم إلغاء عملية معلَّقة
    supports_idempotency: bool = False  # dedup رسمي للمفتاح على الجهاز/المزوّد
    refund: bool = False


@dataclass(frozen=True)
class PaymentRequest:
    """طلب دفع — بلا أي حقل بيانات بطاقة (PCI DSS بالتصميم).

    amount_minor: الوحدات الصغرى الصحيحة (مثلاً سنتيم) — لا floats.
    الحقول الإلزامية أولاً (ترتيب Dataclass سليم).
    """
    amount_minor: int                 # إلزامي — وحدات صغرى > 0
    idempotency_key: str              # إلزامي — مُولَّد محلياً قبل أي إرسال
    currency: str = "DZD"
    local_ref: str = ""               # مرجع جلسة محلية (الفاتورة تُربط لاحقاً)
    timeout_s: float = 60.0

    def __post_init__(self) -> None:
        if isinstance(self.amount_minor, bool) or not isinstance(self.amount_minor, int):
            raise ValueError(f"amount_minor يجب أن يكون صحيحاً (int): {self.amount_minor!r}")
        if self.amount_minor <= 0:
            raise ValueError(f"amount_minor يجب أن يكون > 0: {self.amount_minor}")
        if not isinstance(self.idempotency_key, str) or not self.idempotency_key.strip():
            raise ValueError("idempotency_key إلزامي ولا يمكن أن يكون فارغاً")
        if self.timeout_s <= 0:
            raise ValueError(f"timeout_s يجب أن يكون > 0: {self.timeout_s}")


@dataclass(frozen=True)
class PaymentResult:
    """نتيجة قادمة من Adapter — الحالة النهائية تُشتق منه حصراً."""
    status: PaymentStatus             # إلزامي أولاً
    transaction_id: str = ""          # مرجع الجهاز/المزوّد
    auth_code: str = ""              # كود التفويض (لا بيانات بطاقة)
    message: str = ""
    error_code: str = ""
    terminal_id: str = ""
    occurred_at: str = ""
    from_query: bool = False         # جاءت من query_status؟


class PaymentError(Exception):
    """خطأ domain في نظام الدفع."""


class TransportError(PaymentError):
    """انقطاع/فشل اتصال **أثناء** العملية — الحالة مجهولة (قد يكون أُرسل شيء)."""


class ConnectionFailedError(TransportError):
    """فشل اتصال — ويدعي صاحبه pre_write=True فقط بدليل موثوق.

    تصحيح مراجعة المرحلة2 (دلالات sent): استثناء send وحده **ليس** دليلاً
    على عدم الإرسال (إرسال جزئي عبر TCP/Serial ممكن). القاعدة المحافظة:
    بمجرد بدء محاولة الكتابة تُعتبر العملية «محتملة الإرسال» — وفقط
    إثبات موثوق أن أي بايت لم يصل إلى وسيلة النقل يُعيد sent=False.

    · pre_write=True  → إثبات صريح (Adapter يقرّ أنه لم يبدأ أي كتابة
                        أصلاً: منفذ مغلق · اتصال لم يُفتح) → إعادة مسموحة
    · pre_write=False → الافتراضي المحافظ: النتيجة مجهولة → UNKNOWN
                        وإعادة الإرسال ممنوعة
    · فشل connect() أصلاً = إثبات بالبنية (لم يوجد اتصال أصلاً)
    """

    def __init__(self, message: str, *, pre_write: bool = False):
        super().__init__(message)
        self.pre_write = bool(pre_write)


class ConcurrencyError(PaymentError):
    """الجهاز مشغول بعملية أخرى — محاولة متزامنة مرفوضة."""


class RetryRequiresQueryError(PaymentError):
    """أُرسلت العملية سابقاً وحالتها غير حاسمة — لا إعادة قبل استعلام أو قرار يدوي."""


class UnsupportedOperationError(PaymentError):
    """الجهاز لا يعلن هذه القدرة (Capabilities)."""


class AdapterNotAvailableError(PaymentError):
    """Adapter غير متاح: غير منشور · وثائق مطلوبة · أو ممنوع في الإنتاج."""


class BaseTerminalAdapter(ABC):
    """العقد الموحد لكل أجهزة TPE — لا بروتوكول هنا، كل شيء في Adapters الموثَّقة."""

    adapter_id: str = ""
    display_name: str = ""
    production_safe: bool = True      # False = ممنوع في الإنتاج (المحاكي مثلاً)
    #: هل قد يُرسل هذا الـAdapter بايتات لأي وسيلة نقل؟ False = لا نقل
    #: إطلاقاً: لا معنى لـ«محتمل الإرسال» ولا UNKNOWN — أي استثناء منه
    #: يثبت عدم الإرسال (ERROR قابلة لإعادة). **مسؤوليته الإرسال وحده** —
    #: لا علاقة له بمصدر الدفع (لا يُشتق منه source أبداً)
    writes_to_device: bool = True
    #: مصدر الدفع — مستقل تماماً عن writes_to_device (مراجعة3A):
    #: 'device' (الافتراضي) أو 'manual' فقط — يُشتق منه صف source في0011.
    #: عدم إرسال بيانات لا يجعل أي adapter «يدوياً» (المحاكي/المضيف…)
    payment_source: str = "device"
    capabilities: Capabilities = Capabilities()

    def get_capabilities(self) -> Capabilities:
        return self.capabilities

    @abstractmethod
    def connect(self) -> None:
        """فتح الاتصال — فشله = ConnectionFailedError (لم يُرسل شيء)."""

    @abstractmethod
    def disconnect(self) -> None:
        """إغلاق الاتصال — آمن متكرراً."""

    @abstractmethod
    def is_connected(self) -> bool:
        ...

    @abstractmethod
    def purchase(self, request: PaymentRequest) -> PaymentResult:
        """تنفيذ عملية دفع — الاستثناءات تُرسَّل كما هي (لا إخفاء)."""

    def query_status(self, idempotency_key: str) -> PaymentResult:
        """استعلام حالة عملية سابقة — الافتراضي: غير مدعوم."""
        raise UnsupportedOperationError(
            f"{self.adapter_id}: الجهاز لا يدعم الاستعلام عن الحالة")

    def cancel(self, transaction_ref: str) -> PaymentResult:
        """إلغاء عملية — الافتراضي: غير مدعوم."""
        raise UnsupportedOperationError(
            f"{self.adapter_id}: الجهاز لا يدعم الإلغاء")
