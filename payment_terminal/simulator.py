# -*- coding: utf-8 -*-
"""محاكي جهاز TPE — للاختبارات فقط، **ممنوع في بيئة الإنتاج**.

القدرات والسلوك:
· سلوك قابل للضبط: approve | decline | timeout | timeout_after_approve |
  drop (انقطاع أثناء العملية) | error
· idempotency على مستوى المحاكي: نفس المفتاح → نفس النتيجة (محاكاة دعم
  رسمي للـdedup) — لكن الحماية الحقيقية في Manager لا تعتمد عليه وحده
· عدّادات شفافة: attempt_counts (عدد استدعاءات purchase لكل مفتاح) ·
  charge_count (الخصومات الفعلية) · query_counts — تُستعمل في اختبارات
  منع التكرار والتزامن
· connect_fail لمحاكاة فشل الاتصال قبل إرسال أي بايت
· production_safe = False — TerminalManager يرفضه في وضع الإنتاج
"""
from __future__ import annotations

import time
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
    TransportError,
)

__all__ = ["SimulatorAdapter", "SIMULATOR_BEHAVIORS"]

SIMULATOR_BEHAVIORS = (
    "approve", "decline", "timeout", "timeout_after_approve", "drop", "error",
)


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class SimulatorAdapter(BaseTerminalAdapter):
    """جهاز وهمي للاختبار — لا شبكة ولا أجهزة حقيقية."""

    adapter_id = "simulator"
    display_name = "جهاز وهمي (للاختبار فقط)"
    production_safe = False            # ممنوع في الإنتاج (المتطلب6)

    def __init__(self, behavior: str = "approve", latency_s: float = 0.0,
                 connect_fail: bool = False, support_query: bool = True,
                 support_cancel: bool = True, terminal_id: str = "SIM-01"):
        if behavior not in SIMULATOR_BEHAVIORS:
            raise ValueError(
                f"سلوك غير معروف: {behavior!r} — المتاح: {SIMULATOR_BEHAVIORS}")
        self.behavior = behavior
        self.latency_s = float(latency_s)
        self.connect_fail = bool(connect_fail)
        self.support_query = bool(support_query)
        self.support_cancel = bool(support_cancel)
        self.terminal_id = terminal_id
        self.capabilities = Capabilities(
            query_status=self.support_query,
            cancel=self.support_cancel,
            supports_idempotency=True,   # المحاكي يحاكي dedup رسمي
        )
        self._connected = False
        # عدّادات شفافة للاختبارات
        self.attempt_counts: Dict[str, int] = {}    # استدعاءات purchase
        self.query_counts: Dict[str, int] = {}      # استدعاءات query_status
        self.results: Dict[str, PaymentResult] = {} # نتائج مخزَّنة (idempotent)
        self.charge_count = 0                       # «خصومات» فعلية
        self.concurrent = 0                         # تتبّع التزامن الحالي
        self.max_concurrent = 0

    # —— الاتصال ——
    def connect(self) -> None:
        if self.connect_fail:
            raise ConnectionFailedError(
                "محاكاة: تعذّر فتح الاتصال بالجهاز (قبل أي إرسال)",
                pre_write=True)
        self._connected = True

    def disconnect(self) -> None:
        self._connected = False

    def is_connected(self) -> bool:
        return self._connected

    # —— عملية الدفع ——
    def purchase(self, request: PaymentRequest) -> PaymentResult:
        if not self._connected:
            # لم يصل أي بايت — فشل قبل الإرسال
            raise ConnectionFailedError("محاكاة: الجهاز غير متصل", pre_write=True)
        key = request.idempotency_key
        self.attempt_counts[key] = self.attempt_counts.get(key, 0) + 1
        self.concurrent += 1
        self.max_concurrent = max(self.max_concurrent, self.concurrent)
        try:
            if self.latency_s > 0:
                time.sleep(self.latency_s)

            # idempotency: نفس المفتاح → نفس النتيجة بلا خصم جديد
            if key in self.results:
                return self.results[key]

            if self.behavior in ("timeout", "timeout_after_approve"):
                if self.behavior == "timeout_after_approve":
                    # السيناريو الحاسم: الجهاز خصم فعلاً ثم انقطعت المهلة
                    self._store(key, PaymentResult(
                        status=PaymentStatus.APPROVED,
                        transaction_id=f"SIM-TX-{key[:8]}",
                        auth_code="A98765", terminal_id=self.terminal_id,
                        occurred_at=_now(), message="معاملة مقبولة (محاكاة)"))
                    self.charge_count += 1
                raise TimeoutError("محاكاة: انقضت مهلة الاتصال بالجهاز")

            if self.behavior == "drop":
                # انقطاع أثناء العملية — الحالة مجهولة (قد يكون خُصم)
                raise TransportError("محاكاة: انقطع الاتصال أثناء العملية")

            if self.behavior == "error":
                raise PaymentError("محاكاة: خطأ داخلي في الجهاز")

            if self.behavior == "decline":
                result = PaymentResult(
                    status=PaymentStatus.DECLINED,
                    transaction_id=f"SIM-DX-{key[:8]}",
                    terminal_id=self.terminal_id, occurred_at=_now(),
                    message="مرفوضة (محاكاة)", error_code="DECLINED")
                self.charge_count += 1     # محاولة خصم مرفوضة تُسجَّل أيضاً
                return self._store(key, result)

            # approve (الافتراضي)
            result = PaymentResult(
                status=PaymentStatus.APPROVED,
                transaction_id=f"SIM-TX-{key[:8]}",
                auth_code="A12345", terminal_id=self.terminal_id,
                occurred_at=_now(), message="معاملة مقبولة (محاكاة)")
            self.charge_count += 1
            return self._store(key, result)
        finally:
            self.concurrent -= 1

    # —— الاستعلام والإلغاء ——
    def query_status(self, idempotency_key: str) -> PaymentResult:
        if not self.support_query:
            raise PaymentError("محاكاة: الاستعلام غير مدعوم")
        if not self._connected:
            raise ConnectionFailedError("محاكاة: الجهاز غير متصل", pre_write=True)
        key = idempotency_key
        self.query_counts[key] = self.query_counts.get(key, 0) + 1
        stored = self.results.get(key)
        if stored is not None:
            return PaymentResult(
                status=stored.status, transaction_id=stored.transaction_id,
                auth_code=stored.auth_code, message=stored.message,
                error_code=stored.error_code, terminal_id=stored.terminal_id,
                occurred_at=stored.occurred_at, from_query=True)
        # مفتاح مجهول — لا استعلام ممكن
        return PaymentResult(
            status=PaymentStatus.ERROR, error_code="UNKNOWN_KEY",
            message="لا عملية مسجّلة بهذا المفتاح",
            terminal_id=self.terminal_id, occurred_at=_now(), from_query=True)

    def cancel(self, transaction_ref: str) -> PaymentResult:
        if not self.support_cancel:
            raise PaymentError("محاكاة: الإلغاء غير مدعوم")
        if not self._connected:
            raise ConnectionFailedError("محاكاة: الجهاز غير متصل", pre_write=True)
        for key, res in list(self.results.items()):
            if res.transaction_id == transaction_ref:
                cancelled = PaymentResult(
                    status=PaymentStatus.CANCELLED,
                    transaction_id=res.transaction_id,
                    terminal_id=self.terminal_id, occurred_at=_now(),
                    message="أُلغيت (محاكاة)")
                self.results[key] = cancelled
                return cancelled
        return PaymentResult(
            status=PaymentStatus.ERROR, error_code="NOT_FOUND",
            message="المرجع غير موجود", occurred_at=_now())

    # —— أدوات داخلية ——
    def _store(self, key: str, result: PaymentResult) -> PaymentResult:
        self.results[key] = result
        return result
