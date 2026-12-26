# -*- coding: utf-8 -*-
"""stub مستقلة لـPAX — بلا بروتوكول بلا تخمين (يتطلب وثائق رسمية)."""
from __future__ import annotations

from ._stub import DocsRequiredAdapter

__all__ = ["PAXAdapter"]


class PAXAdapter(DocsRequiredAdapter):
    adapter_id = "pax"
    display_name = "PAX (يتطلب وثائق رسمية)"
    docs_url = "https://www.paxglobal.com/en/developer"
