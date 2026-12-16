"""تذكيرات الديون عبر WhatsApp الرسمي — وحدة نقية بلا Qt.

- لا WhatsApp Business API ولا Selenium ولا أي إرسال تلقائي:
  الرابط https://wa.me/PHONE?text=MESSAGE يفتح محادثة العميل برسالة جاهزة،
  ومدير المتجر هو من يضغط «إرسال» بنفسه داخل واتساب.
- تطبيع الهواتف الجزائرية إلى الصيغة الدولية +213.
"""

from __future__ import annotations

import re
from urllib.parse import quote

WA_ME_BASE = "https://wa.me/"


def normalize_phone(raw) -> str:
    """تحويل رقم جزائري إلى الصيغة الدولية بدون + (213XXXXXXXXX).

    يقبل: 0XXXXXXXXX ، +213XXXXXXXXX ، 00213... ، 213... ، أرقام مفصول بمسافات/شرطات.
    يعيد سلسلة أرقام فقط؛ رقم غير معروف يُترك بعد إزالة الرموز.
    """
    d = re.sub(r"\D", "", str(raw or ""))
    if d.startswith("00"):
        d = d[2:]  # المقدمة الدولية → يبقى213... أو الرقم الوطني
    if d.startswith("213"):
        return d
    if d.startswith("0") and len(d) >= 10:
        return "213" + d[1:]
    return d


def valid_phone(raw) -> bool:
    """هل الرقم صالح لواتساب الجزائر؟ (213 +8..10 أرقام بعده)"""
    n = normalize_phone(raw)
    if not n.startswith("213") or not n.isdigit():
        return False
    rest = n[3:]
    return 8 <= len(rest) <= 10


def reminder_message(name: str, remaining: float, due_date: str, store_name: str) -> str:
    """نص رسالة التذكير (جاهزة للإرسال يدوياً من طرف المدير)."""
    name = (name or "").strip() or "عميلنا الكريم"
    store = (store_name or "").strip() or "ALASIL POS"
    try:
        amount = f"{float(remaining):,.2f}"
    except (TypeError, ValueError):
        amount = str(remaining)
    return (
        f"مرحباً {name}،\n"
        f"نذكّركم بدين مستحق لديكم بمبلغ {amount} د.ج.\n"
        f"تاريخ الاستحقاق: {due_date or '—'}\n"
        f"المتجر: {store}\n"
        f"شكراً لتعاونكم.\n"
        f"— {store}"
    )


def wa_link(raw_phone, message: str) -> str:
    """رابط wa.me الرسمي: يفتح المحادثة والرسالة جاهزة (لا إرسال تلقائي)."""
    phone = normalize_phone(raw_phone)
    return f"{WA_ME_BASE}{phone}?text={quote(str(message or ''), safe='')}"
