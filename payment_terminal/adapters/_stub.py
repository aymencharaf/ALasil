# -*- coding: utf-8 -*-
"""قاعدة الـstubs: لا سلوك ولا بروتوكول — فقط إعلان الحاجة لوثائق رسمية.

سياسة عدم التخمين (إلزامية): كل method يرفع AdapterNotAvailableError —
صفر بايت · صفر اتصال · صفر تخمين لـSDK المصنّف.
"""
from __future__ import annotations

from ..base import (
    AdapterNotAvailableError,
    BaseTerminalAdapter,
    PaymentRequest,
    PaymentResult,
)

__all__ = ["DocsRequiredAdapter"]


class DocsRequiredAdapter(BaseTerminalAdapter):
    """قاعدة مشتركة للـstubs: لا سلوك، فقط إعلان الحاجة لوثائق رسمية."""

    adapter_id = ""
    display_name = ""
    docs_url = ""
    production_safe = False

    def _blocked(self) -> AdapterNotAvailableError:
        return AdapterNotAvailableError(
            f"{self.adapter_id}: adapter غير منفَّذ — يتطلب التحقق من "
            f"الوثائق الرسمية للمصنّف{(' (' + self.docs_url + ')') if self.docs_url else ''} "
            "ولا يُنفَّذ أي بروتوكول بالتخمين")

    def __init__(self, **_config):
        raise self._blocked()

    # تنفيذ واجهة BaseTerminalAdapter برفع الخطأ نفسه (لا سلوك صامت)
    def connect(self) -> None:
        raise self._blocked()

    def disconnect(self) -> None:
        raise self._blocked()

    def is_connected(self) -> bool:
        raise self._blocked()

    def purchase(self, request: PaymentRequest) -> PaymentResult:
        raise self._blocked()
