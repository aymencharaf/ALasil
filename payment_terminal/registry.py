# -*- coding: utf-8 -*-
"""سجل أجهزة الدفع — معرفات + مصانع + حالة التوفر وسلامة الإنتاج.

· adapters غير الموثَّقة تُسجَّل available=False (لا تُنشأ أبداً) —
  لا بروتوكول مفترض في المستودع قبل وثيقة رسمية
· simulator مسجَّل production_safe=False — يُمنع في بيئة الإنتاج
· السجل بسيط (dict) وبلا آثار جانبية عند الاستيراد — التسجيل يحدث في
  payment_terminal.adapters (استيراد مقصود)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from .base import AdapterNotAvailableError, BaseTerminalAdapter

__all__ = ["AdapterInfo", "register", "get", "create", "all_adapters",
           "is_available", "unregister", "clear"]


@dataclass
class AdapterInfo:
    adapter_id: str                      # إلزامي أولاً
    display_name: str                    # إلزامي
    factory: Optional[Callable[..., BaseTerminalAdapter]] = None
    available: bool = True               # False = لا تُنشأ (وثائق/قيد قيد التنفيذ)
    production_safe: bool = True         # False = ممنوع في الإنتاج (المحاكي)
    docs_required: bool = False          # تتطلب وثائق رسمية للمصنّف
    note: str = ""


_REGISTRY: Dict[str, AdapterInfo] = {}


def register(adapter_id: str, display_name: str,
             factory: Optional[Callable[..., BaseTerminalAdapter]] = None,
             *, available: bool = True, production_safe: bool = True,
             docs_required: bool = False, note: str = "") -> AdapterInfo:
    """تسجيل جهاز — يرفض التكرار بوضوح."""
    if not adapter_id or not adapter_id.strip():
        raise ValueError("adapter_id إلزامي")
    if adapter_id in _REGISTRY:
        raise ValueError(f"جهاز مسجَّل مسبقاً: {adapter_id}")
    info = AdapterInfo(
        adapter_id=adapter_id, display_name=display_name, factory=factory,
        available=available, production_safe=production_safe,
        docs_required=docs_required, note=note)
    _REGISTRY[adapter_id] = info
    return info


def get(adapter_id: str) -> AdapterInfo:
    try:
        return _REGISTRY[adapter_id]
    except KeyError:
        raise AdapterNotAvailableError(
            f"جهاز غير مسجَّل: {adapter_id!r}") from None


def create(adapter_id: str, **config) -> BaseTerminalAdapter:
    """إنشاء جهاز من السجل — يرفض غير المتاح قبل أي محاولة تأسيس."""
    info = get(adapter_id)
    if not info.available or info.factory is None:
        raise AdapterNotAvailableError(
            f"{adapter_id} غير متاح للإنشاء — {info.note or 'بدون سبب'}")
    return info.factory(**config)


def all_adapters() -> List[AdapterInfo]:
    return list(_REGISTRY.values())


def is_available(adapter_id: str) -> bool:
    info = _REGISTRY.get(adapter_id)
    return bool(info and info.available)


def unregister(adapter_id: str) -> None:
    """إلغاء تسجيل (للاختبارات/الإضافات الديناميكية)."""
    _REGISTRY.pop(adapter_id, None)


def clear() -> None:
    """تفريغ السجل — للاختبارات فقط."""
    _REGISTRY.clear()
