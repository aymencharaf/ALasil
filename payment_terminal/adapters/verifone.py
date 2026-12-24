# -*- coding: utf-8 -*-
"""stub مستقلة لـVerifone — بلا بروتوكول بلا تخمين (يتطلب وثائق رسمية)."""
from __future__ import annotations

from ._stub import DocsRequiredAdapter

__all__ = ["VerifoneAdapter"]


class VerifoneAdapter(DocsRequiredAdapter):
    adapter_id = "verifone"
    display_name = "Verifone (يتطلب وثائق رسمية)"
    docs_url = "https://www.verifone.com/developers"
