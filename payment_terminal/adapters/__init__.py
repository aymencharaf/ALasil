# -*- coding: utf-8 -*-
"""Adapters المصنّفين — نداءات تسجيل فقط بلا بروتوكولات مفترَضة.

سياسة عدم التخمين (إلزامية):
· Ingenico / Verifone / PAX = **stubs مستقلة** مسجَّلة available=False —
  لا تُنشأ ولها صفر بايت بروتوكول، ورسالتها تنص على ضرورة الوثائق الرسمية
· manual = دفع يدوي بمرجع تفويض — بلا نقل (writes_to_device=False)
· المحاكي مسجَّل production_safe=False (ممنوع في بيئة الإنتاج)
· أي adapter حقيقي يُضاف لاحقاً: فرع مستقل + وثيقة رسمية + مراجعة
"""
from __future__ import annotations

from .. import registry
from ..base import BaseTerminalAdapter
from ..manual import ManualAdapter
from ..simulator import SimulatorAdapter
from ._stub import DocsRequiredAdapter as _DocsRequiredAdapter
from .ingenico import IngenicoAdapter
from .verifone import VerifoneAdapter
from .pax import PAXAdapter

__all__ = ["IngenicoAdapter", "VerifoneAdapter", "PAXAdapter",
           "SimulatorAdapter", "ManualAdapter", "_DocsRequiredAdapter",
           "register_builtins"]

_BUILTINS_REGISTERED = False


def _unavailable_factory(adapter_id: str, docs: str):
    def _factory(**config):
        from ..base import AdapterNotAvailableError
        raise AdapterNotAvailableError(
            f"{adapter_id}: غير مدعوم بعد — {docs}")
    return _factory


def register_builtins() -> None:
    """تسجيل الأجهزة المدمجة — آمن متكرراً (idempotent)."""
    global _BUILTINS_REGISTERED
    if _BUILTINS_REGISTERED:
        return
    registry.register(
        "manual", ManualAdapter.display_name, ManualAdapter,
        available=True, production_safe=True,
        note="دفع يدوي بمرجع تفويض — بلا بروتوكول ولا نقل")
    registry.register(
        "simulator", SimulatorAdapter.display_name, SimulatorAdapter,
        available=True, production_safe=False,
        note="جهاز وهمي للاختبار فقط — ممنوع في بيئة الإنتاج")
    registry.register(
        "ingenico", IngenicoAdapter.display_name,
        _unavailable_factory("ingenico", "وثائق رسمية مطلوبة"),
        available=False, production_safe=False, docs_required=True,
        note="قيد الانتظار: وثائق Ingenico الرسمية")
    registry.register(
        "verifone", VerifoneAdapter.display_name,
        _unavailable_factory("verifone", "وثائق رسمية مطلوبة"),
        available=False, production_safe=False, docs_required=True,
        note="قيد الانتظار: وثائق Verifone الرسمية")
    registry.register(
        "pax", PAXAdapter.display_name,
        _unavailable_factory("pax", "وثائق رسمية مطلوبة"),
        available=False, production_safe=False, docs_required=True,
        note="قيد الانتظار: وثائق PAX الرسمية")
    _BUILTINS_REGISTERED = True


register_builtins()
