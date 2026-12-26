# -*- coding: utf-8 -*-
"""stub مستقلة لـIngenico — بلا بروتوكول بلا تخمين (يتطلب وثائق رسمية)."""
from __future__ import annotations

from ._stub import DocsRequiredAdapter

__all__ = ["IngenicoAdapter"]


class IngenicoAdapter(DocsRequiredAdapter):
    adapter_id = "ingenico"
    display_name = "Ingenico (يتطلب وثائق رسمية)"
    docs_url = "https://developer.ingenico.com"
