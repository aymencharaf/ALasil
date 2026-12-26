# -*- coding: utf-8 -*-
"""تكامل الدفع مع البيع (المرحلةD) — طبقة تشغيل بلا Qt.

الالتزامات (المرحلةD + قيود3B):
· **write-ahead persistence**: PaymentStore على ملف معزول `tpe_payments.db`
  داخل مجلد بيانات التطبيق — مستقل تماماً عن قاعدة العميل `alasil.db`
  (لا Migration · لا لمس مخطط العميل · لا تنفيذ0011)
· **الإنشاء صريح فقط**: `payments_store()` يبني الجدول عند الإعداد —
  لا استدعاء ضمني لـcreate_table من أي عملية دفع (سياسة storage.py)
· **بوابة الإنتاج**: يرفض المحول غير المتاح · يحجب المحاكي في وضع
  الإنتاج (لا «محاكي كجهاز إنتاج» أبداً) · manual مسموح (بلا بروتوكول)
· **لا إعادة إرسال مجهولة**: هذا منطق TerminalManager (write-ahead ·
  sent · استعلام قبل إعادة) — هذه الطبقة لا تتجاوزه أبداً
· لا حقول بطاقة إطلاقاً (PCI DSS بالتصميم) — مبالغ ومراجع فقط
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, Union

from . import registry
from .base import AdapterNotAvailableError, PaymentRequest
from .manager import TerminalManager, new_idempotency_key
from .storage import PaymentStore, create_table

__all__ = ["PAYMENTS_FILE", "is_enabled", "payments_store", "build_manager",
           "amount_minor", "make_request"]

#: ملف سجل الدفع المعزول — بجانب بيانات التطبيق لا داخل قاعدة العميل
PAYMENTS_FILE = "tpe_payments.db"


def is_enabled(cfg: Dict[str, Any]) -> bool:
    """هل نظام الدفع مفعّل في الإعدادات؟ (الافتراضي مفعّل — راجع pterm.*)."""
    return bool(cfg.get("pterm.enabled", True))


def payments_store(app_dir: Union[str, Path]) -> PaymentStore:
    """متجر الدفع المعزول + إنشاء صريح للجدول (idempotent).

    يُستدعى عند الإعداد/الفحص فقط — لا من داخل purchase أبداً.
    """
    path = Path(app_dir) / PAYMENTS_FILE
    store = PaymentStore(path)
    conn = sqlite3.connect(str(path), timeout=15)
    try:
        conn.execute("PRAGMA busy_timeout=8000")
        create_table(conn)
    finally:
        conn.close()
    return store


def amount_minor(total: float) -> int:
    """تحويل المبلغ إلى وحدات صغرى صحيحة (سنتيم) — بلا floats في الطلب."""
    v = int(round(float(total) * 100))
    if v <= 0:
        raise ValueError(f"مبلغ الدفع يجب أن يكون > 0: {total!r}")
    return v


def make_request(total: float, cfg: Dict[str, Any],
                 key: str = None) -> PaymentRequest:
    """طلب دفع من إعدادات pterm.* — مفتاح تفريد يُولَّد قبل أي إرسال."""
    return PaymentRequest(
        amount_minor=amount_minor(total),
        idempotency_key=key or new_idempotency_key(),
        currency=str(cfg.get("pterm.currency") or "DZD"),
        local_ref="",
        timeout_s=float(cfg.get("pterm.timeout_s") or 60.0),
    )


def build_manager(cfg: Dict[str, Any], store: PaymentStore) -> TerminalManager:
    """يبني المدير من إعدادات pterm.* — يرفض المحول غير المتاح والإنتاج غير الآمن.

    يرفع AdapterNotAvailableError برسالة ثنائية اللغة عند أي انتهاك —
    لا يُنشأ مدير أبداً في حالة غير صالحة (لا سقوط صامت إلى جهاز خاطئ).
    """
    adapter_id = str(cfg.get("pterm.adapter") or "manual").strip()
    info = registry.get(adapter_id)          # غير مسجّل → AdapterNotAvailableError
    if not info.available:
        raise AdapterNotAvailableError(
            f"محول غير متاح: {adapter_id} — {info.note or 'وثائق رسمية مطلوبة'}"
            f" / Terminal indisponible: {adapter_id}")
    production = bool(cfg.get("pterm.production_mode", True))
    if not info.production_safe and production:
        raise AdapterNotAvailableError(
            f"{adapter_id}: ممنوع في وضع الإنتاج (جهاز اختبار فقط) — ألغِ وضع "
            f"الإنتاج أو اختر Manual.\n"
            f"{adapter_id} interdit en mode production — choisissez Manual.")
    adapter = registry.create(
        adapter_id, terminal_id=str(cfg.get("pterm.terminal_id") or ""))
    # allow_non_production فقط خارج وضع الإنتاج (المحاكي = تجارب/اختبارات)
    return TerminalManager(adapter, allow_non_production=not production,
                           store=store)
