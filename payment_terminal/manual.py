# -*- coding: utf-8 -*-
"""الدفع اليدوي (ManualAdapter) — قرار المشغّل بمرجع تفويض، بلا أي بروتوكول.

المبادئ (المرحلة3A):
· **لا نقل ولا بايت**: writes_to_device=False — الـmanager لا يعلّم sent
  أبداً، ولا يمكن أن ينشأ UNKNOWN من هذه الواجهة (لا غموض بلا نقل)
· **الإقرار مسبق**: purchase() لا يخترع حالة — يعيد قراراً سجّله المشغّل
  عبر register_decision للمفتاح نفسه («manual.py بمرجع تفويض» كما اشترطته
  مراجعة المرحلة2: APPROVED عبر هذه الواجهة تتطلب auth_code غير فارغ)
· قيود القرارات: APPROVED يحتاج مرجع تفويض · DECLINED يحتاج سبباً ·
  CANCELLED سببه اختياري (افتراضي «إلغاء يدوي») · لا تغيير لقرار مسجَّل
· لا حقول بطاقة إطلاقاً (PCI DSS بالتصميم) — مراجع وأسباب فقط
· **الاستمرارية (مراجعة3A)**: register_decision وحده ذاكرة الجلسة —
  عبر المتجر استخدم TerminalManager.register_manual_decision التي تكتب
  النتيجة النهائية في صف0011 قبل أي فرصة انقطاع (مرجع التفويض يبقى
  بعد إعادة التشغيل ولا تُعاد العملية replay ولا تتحول إلى CANCELLED)
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Dict, Optional

from .base import (
    BaseTerminalAdapter,
    Capabilities,
    ConnectionFailedError,
    PaymentError,
    PaymentRequest,
    PaymentResult,
    PaymentStatus,
)

__all__ = ["ManualAdapter", "validate_manual_decision"]

#: الحالات النهائية التي يجوز للقرار اليدوي إنتاجها
_MANUAL_FINAL = frozenset({
    PaymentStatus.APPROVED, PaymentStatus.DECLINED, PaymentStatus.CANCELLED,
})


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def validate_manual_decision(idempotency_key: str, status: PaymentStatus,
                             auth_code: str = "",
                             message: str = "") -> tuple:
    """قيود القرار اليدوي المجرَّدة — مشتركة بين adapter والmanager.

    يعيد (auth_code, message) مُنقّاة ومهيَّأة (سلب CANCELLED يأخذ
    «إلغاء يدوي») — يرفع ValueError عند أي انتهاك."""
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise ValueError("idempotency_key إلزامي ولا يمكن أن يكون فارغاً")
    if status not in _MANUAL_FINAL:
        raise ValueError(
            "قرار يدوي يقبل APPROVED/DECLINED/CANCELLED فقط — "
            "PENDING/TIMEOUT/ERROR/UNKNOWN أحوال جهاز لا قرار بشري")
    auth = (auth_code or "").strip()
    msg = (message or "").strip()
    if status is PaymentStatus.APPROVED and not auth:
        raise ValueError(
            "تأكيد APPROVED يتطلب مرجع تفويض (auth_code) غير فارغ — "
            "لا تأكيد بلا مرجع")
    if status is PaymentStatus.DECLINED and not msg:
        raise ValueError("رفض DECLINED يتطلب سبباً (message) غير فارغ")
    if status is PaymentStatus.CANCELLED and not msg:
        msg = "إلغاء يدوي"
    return auth, msg


class ManualAdapter(BaseTerminalAdapter):
    """دفع يدوي: قرار مسجَّل مسبقاً بمرجع تفويض — لا جهاز ولا بروتوكول."""

    adapter_id = "manual"
    display_name = "دفع يدوي (بدون جهاز)"
    production_safe = True            # لا بروتوكول = لا خطر إنتاج تقني
    writes_to_device = False          # لا بايت يغادر أبداً
    payment_source = "manual"         # المصدر (مستقل عن النقل أعلاه)
    capabilities = Capabilities(query_status=True, cancel=False)

    def __init__(self, *, terminal_id: str = ""):
        self._connected = False
        self._terminal_id = str(terminal_id or "")
        self._decisions: Dict[str, PaymentResult] = {}
        self.purchase_calls = 0       # عدّاد وصول — لا بروتوكول خلفه

    # —— العقد: اتصال شجري (بلا I/O) ——
    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    # —— تسجيل قرار المشغّل (قبل الشراء) ——
    def register_decision(self, idempotency_key: str, status: PaymentStatus,
                          *, auth_code: str = "",
                          message: str = "") -> None:
        """تسجيل قرار يدوي: APPROVED/DECLINED/CANCELLED بقيوده الصريحة."""
        auth, msg = validate_manual_decision(
            idempotency_key, status, auth_code, message)
        result = PaymentResult(
            status=status, auth_code=auth, message=msg,
            terminal_id=self._terminal_id, occurred_at=_now())
        existing = self._decisions.get(idempotency_key)
        if existing is not None:
            same = (existing.status == result.status
                    and existing.auth_code == result.auth_code
                    and existing.message == result.message)
            if not same:
                raise ValueError(
                    "قرار مسجَّل مسبقاً لهذه العملية ولا يُغيَّر — "
                    "المفتاح لكل نية دفع واحدة")
            return                      # إعادة تسجيل مطابق — idempotent
        self._decisions[idempotency_key] = result

    def peek_decision(self, idempotency_key: str):
        """قراءة قرار مسجَّل (بلا تغيير) — للفحص قبل الحفظ في المتجر."""
        return self._decisions.get(idempotency_key)

    # —— العقد ——
    def purchase(self, request: PaymentRequest) -> PaymentResult:
        if not self._connected:
            raise ConnectionFailedError(
                "الدفع اليدوي غير مهيأ (لم يُستدعَ connect) — لم يُرسل شيء",
                pre_write=True)
        self.purchase_calls += 1
        decision = self._decisions.get(request.idempotency_key)
        if decision is None:
            raise PaymentError(
                "لا قرار يدوي مسجَّل لهذه العملية — سجّل القرار عبر "
                "register_decision قبل الشراء")
        return decision

    def query_status(self, idempotency_key: str) -> PaymentResult:
        """حالة القرار المسجَّل — من الذاكرة لا من جهاز."""
        decision = self._decisions.get(idempotency_key)
        if decision is None:
            return PaymentResult(
                status=PaymentStatus.UNKNOWN,
                message="لا قرار يدوي مسجَّل لهذه العملية",
                occurred_at=_now())
        return replace(decision, from_query=True, occurred_at=_now())
