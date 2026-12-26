"""نماذج فواتير احترافية مع QR يفتح الفاتورة على الهاتف.

خمسة نماذج جديدة (نفس المعرفات القديمة حفاظاً على الإعداد المحفوظ):
teal «فاتورة حديثة» · navy «نموذج الشركات» · contractor «مقاولات ورسمية»
orange «فاتورة مميزة» · gold «فاتورة فاخرة».

كل نماذج: رأس علامة تجارية · شبكة بيانات فاتورة (رقم/تاريخ/كاشير/دفع/حالة)
· جدول بندود مخطط بشرائط · صندوق إجماليات (فرعي/خصم/ضريبة/إجمالي/مدفوع/باقي)
· تذييل QR + شكراً + توقيع — بتنسيق آمن لـQTextDocument.
"""
import os
import re
import hashlib
from html import escape
from urllib.parse import quote, urlsplit, urlunsplit
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSizeF, QMarginsF
from PySide6.QtGui import QPageSize, QPageLayout, QTextDocument
from PySide6.QtPrintSupport import QPrinter, QPrintDialog
from PySide6.QtWidgets import QDialog, QVBoxLayout, QPushButton, QTextBrowser

# ملفات الفاتورة تُولَّد في %APPDATA% (قابل للكتابة) — لا في مجلد التثبيت.
ASSETS = Path(os.getenv("APPDATA", str(Path.home()))) / "ALASIL" / "receipts"
ASSETS.mkdir(parents=True, exist_ok=True)

TEMPLATES = [
    {"id": "teal", "name": "فاتورة حديثة", "desc": "رأس أخضر · جدول منظّم · إجمالي بارز"},
    {"id": "navy", "name": "نموذج الشركات", "desc": "تصميم رسمي كحلي · شارة برتقالية"},
    {"id": "contractor", "name": "مقاولات ورسمية", "desc": "أرقام بنود · توقيع · إطار ثقيل"},
    {"id": "orange", "name": "فاتورة مميزة", "desc": "لمسة برتقالية · توقيع · شريط سفلي"},
    {"id": "gold", "name": "فاتورة فاخرة", "desc": "إطار ذهبي · خلفية كريمية · أناقة"},
]


def invoice_public_url(invoice_no: str) -> str:
    try:
        import scanner_server
        parts = urlsplit(scanner_server.scan_url())
        return urlunsplit((parts.scheme, parts.netloc,
                           "/i/" + quote(str(invoice_no), safe=""), parts.query, ""))
    except Exception:
        # An offline preview cannot grant invoice access (no default token).
        return "http://127.0.0.1:8765/i/" + quote(str(invoice_no), safe="")


def _invoice_path(invoice_no, suffix):
    name = str(invoice_no or "")
    if (not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,119}", name)
            or name.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *{f"COM{i}" for i in range(1, 10)}, *{f"LPT{i}" for i in range(1, 10)}}):
        name = "invoice_" + hashlib.sha256(name.encode()).hexdigest()[:16]
    return ASSETS / (name + suffix)


def _qr(invoice_no: str) -> str:
    try:
        from qrlib import qr_data_uri
        return qr_data_uri(invoice_public_url(invoice_no), scale=5, border=2)
    except Exception:
        return ""


def _store():
    try:
        import database as db
        return {
            "name": db.get_setting("store_name", "ALASIL POS") or "ALASIL POS",
            "phone": db.get_setting("store_phone", "0550 00 00 00") or "0550 00 00 00",
            "city": db.get_setting("store_city", "الجزائر") or "الجزائر",
        }
    except Exception:
        return {"name": "ALASIL POS", "phone": "0550 00 00 00", "city": "الجزائر"}


def _rows_html(items, cols="name,qty,price,total", zebra=None, border="#e2e8f0"):
    """بنود الجدول — أرقام محاذاة يساراً + شرائط zebra اختيارية."""
    out = []
    for i, it in enumerate(items, 1):
        qty = it.get("qty") or 0
        price = float(it.get("price") or 0)
        total = float(it.get("total") or price * qty)
        name = escape(str(it.get("name") or ""))
        if not isinstance(qty, (int, float)):
            raise ValueError("Invalid receipt quantity")
        bg = f"background:{zebra[i % 2]};border:1px solid {border};" if zebra \
            else f"border:1px solid {border};"
        num = f"style='{bg}text-align:center'"
        cell = f"style='{bg}text-align:left'"
        nam = f"style='{bg}text-align:right'"
        if cols == "num":
            out.append(
                f"<tr><td {num}>{i:03d}</td><td {nam}>{name}</td>"
                f"<td {num}>{qty}</td><td {cell}>{price:,.2f}</td><td {cell}>{total:,.2f}</td></tr>"
            )
        else:
            out.append(
                f"<tr><td {nam}>{name}</td><td {num}>{qty}</td>"
                f"<td {cell}>{price:,.2f}</td><td {cell}>{total:,.2f}</td></tr>"
            )
    if not out:
        empty_style = f"border:1px solid {border};text-align:center"
        return f"<tr><td colspan='5' style='{empty_style}'>لا توجد بنود</td></tr>"
    return "".join(out)


def _method(sale):
    return {"cash": "نقداً", "card": "بطاقة", "mixed": "مختلط", "credit": "آجل"}.get(
        sale.get("payment_method"), sale.get("payment_method") or "—"
    )


def _status(sale):
    st = sale.get("status") or "completed"
    return {
        "completed": ("مكتمل", "#16a34a"),
        "returned": ("مرتجع", "#dc2626"),
        "held": ("معلّق", "#d97706"),
    }.get(st, (st, "#64748b"))


def sample_sale():
    return {
        "invoice_no": "INV-MODEL-001",
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "subtotal": 3245.0,
        "discount": 50.0,
        "tax": 0.0,
        "total": 3195.0,
        "paid": 3195.0,
        "change_due": 0.0,
        "payment_method": "cash",
        "status": "completed",
    }, [
        {"name": "استشارة", "qty": 10, "price": 75, "total": 750},
        {"name": "إدارة مشروع", "qty": 15, "price": 85, "total": 1275},
        {"name": "تحليل بيانات", "qty": 8, "price": 100, "total": 800},
        {"name": "كتابة تقرير", "qty": 6, "price": 70, "total": 420},
    ]


def _meta_cells(sale, cashier, method, st_label, st_color, label_bg="#f1f5f9",
                label_fg="#475569", border="#e2e8f0"):
    """شبكة بيانات الفاتورة:4 خانات موحّدة (رقم · تاريخ · كاشير · دفع/حالة)."""
    inv = str(sale.get("invoice_no") or "")
    def cell(label, value):
        return (
            f"<td style='border:1px solid {border};padding:6px 10px'>"
            f"<span style='color:{label_fg};font-size:10px'>{label}</span><br>"
            f"<b style='font-size:12px'>{value}</b></td>"
        )
    return (
        "<table width='100%' cellspacing='0' cellpadding='0' style='border-collapse:collapse'>"
        f"<tr>{cell('رقم الفاتورة', inv)}{cell('التاريخ', sale.get('created_at') or '—')}"
        f"{cell('الكاشير', cashier)}{cell('طريقة الدفع', method)}</tr>"
        "</table>"
        f"<div style='margin-top:6px;font-size:11px;color:{label_fg}'>الحالة: "
        f"<b style='background:{st_color};color:#fff;padding:2px 10px'>{st_label}</b></div>"
    )


def _totals_block(sale, dzd, bg, fg, row_alt="#ffffff", label_fg=None, border="#e2e8f0",
                  total_bg=None, total_fg=None, width="300"):
    """صندوق الإجماليات: فرعي · خصم · ضريبة · إجمالي · مدفوع · باقي."""
    label_fg = label_fg or "#475569"
    total_bg = total_bg or bg
    total_fg = total_fg or fg
    sub = float(sale.get("subtotal") or 0)
    disc = float(sale.get("discount") or 0)
    tax = float(sale.get("tax") or 0)
    tot = float(sale.get("total") or 0)
    paid = float(sale.get("paid") or 0)
    change = float(sale.get("change_due") or 0)

    def row(label, value, style=""):
        return (f"<tr style='{style}'><td style='border:1px solid {border};padding:5px 10px;"
                f"color:{label_fg};background:{row_alt}'>{label}</td>"
                f"<td style='border:1px solid {border};padding:5px 10px;text-align:left;"
                f"background:{row_alt}'>{value}</td></tr>")

    rows = (
        row("المجموع الفرعي", f"{sub:,.2f}")
        + row("الخصم", f"{disc:,.2f}")
        + row("الضريبة", f"{tax:,.2f}")
        + row("المدفوع", f"{paid:,.2f}")
    )
    if change > 0.001:
        rows += row("الباقي", f"{change:,.2f}")
    rows += (
        f"<tr><td style='border:1px solid {border};padding:8px 10px;background:{total_bg};"
        f"color:{total_fg};font-weight:900;font-size:14px'>الإجمالي المستحق</td>"
        f"<td style='border:1px solid {border};padding:8px 10px;text-align:left;"
        f"background:{total_bg};color:{total_fg};font-weight:900;font-size:16px'>"
        f"{tot:,.2f} {dzd}</td></tr>"
    )
    return f"<table width='{width}' cellspacing='0' cellpadding='0' style='border-collapse:collapse'>{rows}</table>"


def _footer(qr_img, url, method, cashier, thanks="شكراً لتعاملكم معنا", color="#64748b"):
    url = escape(url)
    return (
        f"<table width='100%' style='margin-top:18px'><tr>"
        f"<td style='vertical-align:top'>{qr_img}"
        f"<div style='font-size:9px;color:{color};max-width:150px'>{url}</div></td>"
        f"<td style='text-align:left;vertical-align:top;font-size:11px;color:{color}'>"
        f"طريقة الدفع: <b>{method}</b><br>الكاشير: {cashier}<br>"
        f"<b style='font-size:13px'>{thanks}</b></td>"
        "</tr></table>"
    )


def receipt_html(sale, items, cashier="ALASIL", lang="ar", template="teal"):
    st = _store()
    inv = str(sale.get("invoice_no") or "")
    qr = _qr(inv)
    qr_img = f"<img src='{qr}' width='100' height='100' alt='QR'/>" if qr else ""
    url = invoice_public_url(inv)
    sale = {k: escape(v) if isinstance(v, str) else v for k, v in sale.items()}
    st = {k: escape(str(v)) for k, v in st.items()}
    inv = escape(inv)
    cashier = escape(str(cashier))
    method = _method(sale)
    st_label, st_color = _status(sale)
    dzd = "د.ج"
    rows = _rows_html(items, zebra=("#ffffff", "#f8fafc"))
    rows_n = _rows_html(items, "num", zebra=("#ffffff", "#f8fafc"))
    tpl = template if template in {t["id"] for t in TEMPLATES} else "teal"
    meta = _meta_cells(sale, cashier, method, st_label, st_color)

    # ---------------------------------------------------------------- teal
    if tpl == "teal":
        totals = _totals_block(sale, dzd, "#0f766e", "#ffffff",
                               row_alt="#f0fdfa", border="#ccfbf1",
                               total_bg="#0f766e", total_fg="#ffffff")
        return f"""
        <html dir="rtl"><body style="margin:0;font-family:Tahoma,sans-serif;background:#fff;color:#1e293b">
          <table width="100%" cellspacing="0" cellpadding="0" style="background:#0f766e">
            <tr>
              <td style="padding:20px 26px">
                <div style="font-size:30px;font-weight:900;color:#ffffff;letter-spacing:1px">INVOICE</div>
                <div style="color:#ccfbf1;font-size:13px;margin-top:2px">فاتورة بيع — {st['name']}</div>
              </td>
              <td style="text-align:left;padding:20px 26px;font-size:12px;color:#ffffff">
                <b style="font-size:15px">{st['name']}</b><br>{st['city']}<br>{st['phone']}
              </td>
            </tr>
          </table>
          <div style="padding:18px 26px">
            <div style="font-size:11px;font-weight:800;color:#0f766e;margin-bottom:6px">بيانات الفاتورة</div>
            {meta}
            <div style="font-size:11px;font-weight:800;color:#0f766e;margin:14px 0 6px">البنود</div>
            <table width="100%" cellspacing="0" cellpadding="7" style="border-collapse:collapse">
              <tr style="background:#0f766e;color:#fff">
                <th style="border:1px solid #0f766e">الوصف</th>
                <th style="border:1px solid #0f766e">الكمية</th>
                <th style="border:1px solid #0f766e">السعر</th>
                <th style="border:1px solid #0f766e">المجموع</th>
              </tr>
              {rows}
            </table>
            <table width="100%" style="margin-top:14px"><tr>
              <td>{totals}</td>
              <td style="text-align:left;vertical-align:bottom;font-size:11px;color:#64748b">
                امسح رمز QR لفتح هذه الفاتورة على الهاتف.
              </td>
            </tr></table>
            <div style="clear:both;border-top:2px solid #ccfbf1;margin-top:16px;padding-top:8px">
              {_footer(qr_img, url, method, cashier, "شكراً لتعاملكم معنا", "#0f766e")}
            </div>
          </div>
        </body></html>
        """

    # ---------------------------------------------------------------- navy
    if tpl == "navy":
        totals = _totals_block(sale, dzd, "#0f1f4b", "#ffffff",
                               row_alt="#f8fafc", border="#cbd5e1",
                               total_bg="#0f1f4b", total_fg="#ffd066")
        badge = ("<table cellspacing='0' cellpadding='0'><tr>"
                 "<td style='background:#f97316;color:#fff;padding:9px 26px;"
                 "font-weight:900;font-size:20px;letter-spacing:2px'>INVOICE</td>"
                 "</tr></table>")
        return f"""
        <html dir="rtl"><body style="margin:0;font-family:Tahoma,sans-serif;background:#fff;color:#1e293b">
          <table width="100%" cellspacing="0" cellpadding="0">
            <tr>
              <td style="width:14px;background:#0f1f4b">&nbsp;</td>
              <td style="padding:22px 26px">
                <table width="100%"><tr>
                  <td>
                    <div style="font-size:24px;font-weight:900;color:#0f1f4b">{st['name']}</div>
                    <div style="font-size:12px;color:#64748b">{st['city']} · {st['phone']}</div>
                  </td>
                  <td style="text-align:left">{badge}</td>
                </tr></table>
                <div style="border-bottom:3px solid #0f1f4b;margin-top:12px"></div>
                <div style="margin-top:12px">{meta}</div>
                <table width="100%" cellspacing="0" cellpadding="8" style="margin-top:14px;border-collapse:collapse">
                  <tr style="background:#0f1f4b;color:#fff">
                    <th style="border:1px solid #0f1f4b">الوصف</th>
                    <th style="border:1px solid #0f1f4b">الكمية</th>
                    <th style="border:1px solid #0f1f4b">السعر</th>
                    <th style="border:1px solid #0f1f4b">المجموع</th>
                  </tr>
                  {rows}
                </table>
                <table width="100%" style="margin-top:14px"><tr>
                  <td>{totals}</td>
                  <td style="text-align:left;vertical-align:top">{qr_img}
                    <div style="font-size:9px;color:#64748b;max-width:140px">{url}</div>
                  </td>
                </tr></table>
                <div style="clear:both;border-top:1px solid #cbd5e1;margin-top:14px;padding-top:8px">
                  {_footer("", "", method, cashier, "شكراً لتعاملكم — مع التقدير، فريق {st['name']}", "#64748b")}
                </div>
              </td>
            </tr>
          </table>
        </body></html>
        """

    # ----------------------------------------------------------- contractor
    if tpl == "contractor":
        totals = _totals_block(sale, dzd, "#1e3a5f", "#ffffff",
                               row_alt="#ffffff", border="#94a3b8",
                               total_bg="#1e3a5f", total_fg="#ffffff", width="320")
        return f"""
        <html dir="rtl"><body style="font-family:Tahoma;margin:26px;color:#0f172a">
          <table width="100%"><tr>
            <td>
              <div style="font-size:38px;font-weight:900;color:#1e3a5f;letter-spacing:3px">INVOICE</div>
              <div style="font-size:12px;color:#475569;margin-top:4px">فاتورة رسمية — {st['name']}</div>
            </td>
            <td style="text-align:left">
              <table cellspacing="0" cellpadding="0"><tr>
                <td style="background:#1e3a5f;color:#fff;padding:10px 16px;text-align:center">
                  <b style="font-size:16px">{st['name']}</b><br>
                  <span style="font-size:11px">{st['city']} · {st['phone']}</span>
                </td>
              </tr></table>
              <div style="margin-top:8px">{qr_img}</div>
            </td>
          </tr></table>
          <div style="background:#1e3a5f;color:#fff;padding:7px 12px;margin:16px 0 10px;font-weight:800;font-size:13px">
            بيانات الفاتورة
          </div>
          {meta}
          <table width="100%" cellspacing="0" cellpadding="8" style="margin-top:14px;border-collapse:collapse;border:2px solid #1e3a5f">
            <tr style="background:#e2e8f0;color:#0f172a">
              <th style="border:1px solid #1e3a5f;width:36px">#</th>
              <th style="border:1px solid #1e3a5f">الوصف</th>
              <th style="border:1px solid #1e3a5f">الكمية</th>
              <th style="border:1px solid #1e3a5f">سعر الوحدة</th>
              <th style="border:1px solid #1e3a5f">المجموع</th>
            </tr>
            {rows_n}
          </table>
          <table width="100%" style="margin-top:16px"><tr>
            <td>{totals}</td>
            <td style="text-align:left;vertical-align:bottom">
              <div style="font-size:11px;color:#475569">التوقيع المستلم:</div>
              <div style="border-bottom:2px solid #1e3a5f;width:180px;margin-top:18px">&nbsp;</div>
              <div style="font-size:10px;color:#64748b;margin-top:4px">{url}</div>
            </td>
          </tr></table>
          <div style="clear:both;margin-top:18px;font-size:11px;color:#64748b;border-top:1px solid #cbd5e1;padding-top:8px">
            {_footer("", "", method, cashier, "شكراً لتعاملكم معنا", "#64748b")}
          </div>
        </body></html>
        """

    # ------------------------------------------------------------- orange
    if tpl == "orange":
        totals = _totals_block(sale, dzd, "#e85d04", "#ffffff",
                               row_alt="#fff7ed", border="#fed7aa",
                               total_bg="#e85d04", total_fg="#ffffff")
        letter = (st["name"] or "A").strip()[:1].upper()
        return f"""
        <html dir="rtl"><body style="font-family:Tahoma;margin:0;color:#334155;background:#fff">
          <table width="100%" cellspacing="0" cellpadding="0">
            <tr><td style="height:12px;background:#e85d04">&nbsp;</td></tr>
          </table>
          <div style="padding:20px 30px 6px">
            <table width="100%"><tr>
              <td>
                <table cellspacing="0" cellpadding="0"><tr>
                  <td style="background:#e85d04;color:#fff;width:58px;height:58px;text-align:center;
                             font-size:30px;font-weight:900">{letter}</td>
                </tr></table>
                <div style="font-size:18px;font-weight:900;color:#e85d04;margin-top:6px">{st['name']}</div>
                <div style="font-size:11px;color:#64748b">{st['city']} · {st['phone']}</div>
              </td>
              <td style="text-align:center">
                <div style="font-size:34px;color:#e85d04;font-weight:900;letter-spacing:2px">فاتورة</div>
                <div style="font-size:13px;color:#334155">رقم {inv}</div>
              </td>
              <td style="text-align:left;vertical-align:top">{qr_img}</td>
            </tr></table>
            <div style="border-bottom:2px dashed #fed7aa;margin-top:12px"></div>
            <div style="margin-top:12px">{meta}</div>
            <table width="100%" cellspacing="0" cellpadding="8" style="margin-top:14px;border-collapse:collapse">
              <tr style="background:#e85d04;color:#fff">
                <th style="border:1px solid #e85d04">الوصف</th>
                <th style="border:1px solid #e85d04">الكمية</th>
                <th style="border:1px solid #e85d04">السعر</th>
                <th style="border:1px solid #e85d04">المجموع</th>
              </tr>
              {rows}
            </table>
            <table width="100%" style="margin-top:14px"><tr>
              <td>{totals}</td>
              <td style="text-align:left;vertical-align:bottom">
                <div style="font-size:11px;color:#64748b">التوقيع:</div>
                <div style="border-bottom:2px solid #e85d04;width:170px;margin-top:16px">&nbsp;</div>
              </td>
            </tr></table>
            <div style="clear:both;margin-top:14px">
              {_footer(qr_img, url, method, cashier, "شكراً لتعاملكم معنا — نتمنى لكم يوماً سعيداً", "#e85d04")}
            </div>
          </div>
          <table width="100%" cellspacing="0" cellpadding="0" style="margin-top:14px">
            <tr><td style="height:12px;background:#e85d04">&nbsp;</td></tr>
          </table>
        </body></html>
        """

    # ---------------------------------------------------------------- gold
    if tpl == "gold":
        totals = _totals_block(sale, dzd, "#b8860b", "#ffffff",
                               row_alt="#fdf9ef", border="#e6d9b8",
                               total_bg="#b8860b", total_fg="#ffffff", width="300")
        return f"""
        <html dir="rtl"><body style="font-family:Tahoma;background:#f6f1e8;margin:0;padding:18px;color:#3f3f3f">
          <table width="100%" cellspacing="0" cellpadding="0" style="background:#b8860b">
            <tr><td style="height:8px">&nbsp;</td></tr>
          </table>
          <div style="background:#fffdf8;padding:22px 26px;border:1px solid #e6d9b8">
            <table width="100%"><tr>
              <td>
                <div style="font-size:12px;letter-spacing:4px;color:#b8860b;font-weight:800">INVOICE</div>
                <div style="font-size:24px;font-weight:900;color:#8a6d1f">{st['name']}</div>
                <div style="font-size:11px;color:#8a7a55">{st['city']} · {st['phone']}</div>
              </td>
              <td style="text-align:left;vertical-align:top">
                <table cellspacing="0" cellpadding="0"><tr>
                  <td style="background:#8a6d1f;color:#ffd066;padding:10px 14px;text-align:center;
                             font-size:17px;font-weight:900">★<br>
                    <span style="font-size:9px;color:#fff8e1">FACTORING</span>
                  </td>
                </tr></table>
              </td>
            </tr></table>
            <table width="100%" style="margin-top:10px">
              <tr><td style="border-top:2px solid #b8860b" colspan="2">&nbsp;</td></tr>
            </table>
            <div style="margin-top:12px">{meta}</div>
            <table width="100%" cellspacing="0" cellpadding="8" style="margin-top:14px;border-collapse:collapse">
              <tr style="background:#b8860b;color:#fff">
                <th style="border:1px solid #8a6d1f">الصنف</th>
                <th style="border:1px solid #8a6d1f">الكمية</th>
                <th style="border:1px solid #8a6d1f">السعر</th>
                <th style="border:1px solid #8a6d1f">المجموع</th>
              </tr>
              {rows}
            </table>
            <table width="100%" style="margin-top:14px"><tr>
              <td>{totals}</td>
              <td style="text-align:left;vertical-align:top">{qr_img}
                <div style="font-size:9px;color:#8a7a55;max-width:140px">{url}</div>
              </td>
            </tr></table>
            <table width="100%" style="margin-top:16px"><tr>
              <td style="border-top:1px solid #e6d9b8;padding-top:8px">
                {_footer("", "", method, cashier, "شكراً لثقتكم — فريق {st['name']}", "#8a7a55")}
              </td>
            </tr></table>
          </div>
          <table width="100%" cellspacing="0" cellpadding="0" style="margin-top:14px">
            <tr><td style="height:8px;background:#b8860b">&nbsp;</td></tr>
          </table>
        </body></html>
        """

    # teal (default) — أي معرف غير معروف يعود للفاتورة الحديثة
    return receipt_html(sale, items, cashier, lang, "teal")


# ---------------------------------------------------------------------------
# فاتورة حرارية شريطية (80 مم) — للطابعات الحرارية
# ---------------------------------------------------------------------------
def thermal_receipt_html(sale, items, cashier="ALASIL", lang="ar"):
    """فاتورة ضيقة لورق حراري80مم: رأس المحل · بنود · إجماليات · QR."""
    st = _store()
    inv = str(sale.get("invoice_no") or "")
    qr = _qr(inv)
    qr_img = f"<img src='{qr}' width='72' height='72' alt='QR'/><br>" if qr else ""
    sale = {k: escape(v) if isinstance(v, str) else v for k, v in sale.items()}
    st = {k: escape(str(v)) for k, v in st.items()}
    inv = escape(inv)
    cashier = escape(str(cashier))
    method = _method(sale)
    st_label, st_color = _status(sale)
    dzd = "د.ج"
    sub = float(sale.get("subtotal") or 0)
    disc = float(sale.get("discount") or 0)
    tax = float(sale.get("tax") or 0)
    tot = float(sale.get("total") or 0)
    paid = float(sale.get("paid") or 0)
    change = float(sale.get("change_due") or 0)

    lines = []
    for it in items:
        qty = it.get("qty") or 0
        price = float(it.get("price") or 0)
        total = float(it.get("total") or price * qty)
        name = escape(str(it.get("name") or "")[:22])
        lines.append(
            f"<tr><td style='padding:1px 0'>{name}</td>"
            f"<td style='text-align:left;padding:1px 0'>{qty:g} × {price:,.2f}</td>"
            f"<td style='text-align:left;padding:1px 0'>{total:,.2f}</td></tr>"
        )
    rows = "".join(lines) or "<tr><td colspan='3' style='text-align:center'>لا توجد بنود</td></tr>"

    def trow(label, value, bold=False):
        style = "font-weight:900;font-size:13px" if bold else ""
        return (f"<tr><td style='padding:1px 0;{style}'>{label}</td>"
                f"<td style='text-align:left;padding:1px 0;{style}'>{value}</td></tr>")

    paid_rows = trow("المدفوع", f"{paid:,.2f}")
    if change > 0.001:
        paid_rows += trow("الباقي", f"{change:,.2f}")

    return f"""
    <html dir="rtl"><body style="font-family:Tahoma,sans-serif;margin:0;color:#111;font-size:12px">
      <div style="text-align:center">
        <div style="font-size:16px;font-weight:900">{st['name']}</div>
        <div style="font-size:10px">{st['city']} · {st['phone']}</div>
        <div style="border-top:1px dashed #333;margin:4px 0"></div>
        <div style="font-size:11px">فاتورة <b>{inv}</b></div>
        <div style="font-size:10px">{sale.get('created_at')} · الكاشير: {cashier}</div>
        <div style="font-size:10px">الحالة: <b style="color:#fff;background:{st_color};padding:1px 6px">{st_label}</b></div>
        <div style="border-top:1px dashed #333;margin:4px 0"></div>
      </div>
      <table width="100%" cellspacing="0" cellpadding="0" style="font-size:11px">
        <tr style="font-weight:900;border-bottom:1px solid #333">
          <td>الصنف</td><td style="text-align:left">كمية × سعر</td><td style="text-align:left">المبلغ</td>
        </tr>
        {rows}
      </table>
      <div style="border-top:1px dashed #333;margin:4px 0"></div>
      <table width="100%" cellspacing="0" cellpadding="0">
        {trow("المجموع الفرعي", f"{sub:,.2f}")}
        {trow("الخصم", f"{disc:,.2f}")}
        {trow("الضريبة", f"{tax:,.2f}")}
        {paid_rows}
        {trow("الإجمالي", f"{tot:,.2f} {dzd}", bold=True)}
      </table>
      <div style="border-top:1px dashed #333;margin:4px 0"></div>
      <div style="text-align:center;font-size:11px">
        طريقة الدفع: <b>{method}</b>
        <div style="margin-top:4px">{qr_img}<span style="font-size:9px">امسح لفتح الفاتورة</span></div>
        <div style="margin-top:6px;font-weight:800">شكراً لتعاملكم معنا</div>
      </div>
    </body></html>
    """


def print_thermal_receipt(parent, sale, items, cashier="ALASIL", lang="ar"):
    """طباعة على طابعة حرارية80مم (شريطية) — نافذة اختيار الطابعة.

    يُرجع True إذا طُبعت، False إذا أُلغيت نافذة الطباعة.
    """
    html = thermal_receipt_html(sale, items, cashier, lang)
    try:
        (_invoice_path(sale.get("invoice_no"), ".thermal.html")).write_text(
            html, encoding="utf-8")
    except Exception:
        pass
    printer = QPrinter(QPrinter.HighResolution)
    printer.setPageSize(QPageSize(QSizeF(80, 200), QPageSize.Unit.Millimeter))
    try:
        printer.setPageMargins(QMarginsF(2, 2, 2, 2), QPageLayout.Unit.Millimeter)
    except Exception:
        pass
    dlg = QPrintDialog(printer, parent)
    if dlg.exec() != QPrintDialog.Accepted:
        return False
    doc = QTextDocument()
    doc.setHtml(html)
    try:
        page_w = printer.pageRect(QPrinter.Unit.Point).width()
        doc.setPageSize(QSizeF(page_w, doc.size().height()))
    except Exception:
        pass
    doc.print_(printer)
    return True


def show_and_print(parent, sale, items, cashier, lang="ar", template=None):
    import database as db
    tpl = template or db.get_setting("invoice_template", "teal") or "teal"
    html = receipt_html(sale, items, cashier, lang, tpl)
    try:
        (_invoice_path(sale["invoice_no"], ".html")).write_text(html, encoding="utf-8")
    except Exception:
        pass
    dlg = QDialog(parent)
    names = {t["id"]: t["name"] for t in TEMPLATES}
    dlg.setWindowTitle("فاتورة — " + names.get(tpl, tpl))
    dlg.resize(640, 720)
    lay = QVBoxLayout(dlg)
    view = QTextBrowser()
    view.setOpenExternalLinks(True)
    view.setHtml(html)
    lay.addWidget(view)
    btn = QPushButton("🖨  طباعة")
    btn.setStyleSheet("background:#2ea44f;color:white;padding:12px;border-radius:6px;font-weight:800;")

    def do_print():
        printer = QPrinter(QPrinter.HighResolution)
        dlg_p = QPrintDialog(printer, parent)
        if dlg_p.exec() == QPrintDialog.Accepted:
            doc = QTextDocument()
            doc.setHtml(html)
            doc.print_(printer)
        pdf = _invoice_path(sale["invoice_no"], ".pdf")
        p2 = QPrinter(QPrinter.HighResolution)
        p2.setOutputFormat(QPrinter.PdfFormat)
        p2.setOutputFileName(str(pdf))
        doc2 = QTextDocument()
        doc2.setHtml(html)
        doc2.print_(p2)

    btn.clicked.connect(do_print)
    lay.addWidget(btn)
    close = QPushButton("إغلاق")
    close.clicked.connect(dlg.accept)
    lay.addWidget(close)
    dlg.exec()
    return html


def render_preview_png(sale, items, cashier="ALASIL", lang="ar", template="teal",
                       path=None, width=760):
    """عرض النموذج كصورة PNG (للمعاينة/الاختبارات)."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    html = receipt_html(sale, items, cashier, lang, template)
    doc = QTextDocument()
    doc.setHtml(html)
    h = max(500, int(doc.size().height()) + 24)
    img = QImage(width, h, QImage.Format_ARGB32)
    img.fill(0xFFFFFFFF)
    p = QPainter(img)
    doc.drawContents(p, QRectF(0, 0, float(width), float(h)))
    p.end()
    out = Path(path) if path else (ASSETS / f"preview_{template}.png")
    img.save(str(out))
    return out
