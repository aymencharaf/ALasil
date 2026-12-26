# -*- coding: utf-8 -*-
"""ALASIL POS — مكوّنات UI المشتركة (Design System).

كل صفحة تبني عناصرها من هنا لضمان توحّد الألوان والأحجام والمسافات
دون تكرار Style Sheets. لا يحتوي أي منطق تجاري — واجهات فقط.
"""
from PySide6.QtCore import Qt, QByteArray, QRectF, QSize
from PySide6.QtGui import (
    QColor, QFont, QPainter, QPixmap, QPen, QBrush, QPainterPath,
)
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget, QHeaderView, QAbstractItemView,
)

from theme import COLORS, apply_shadow, role_colors

# ===== حدود الارتفاع الموحّدة =====
BTN_H = 36
BTN_H_SM = 28
BTN_H_LG = 44

_VARIANTS = {
    "primary": ("btnPrimary", None),
    "success": ("btnSuccess", None),
    "warning": ("btnWarning", None),
    "danger": ("btnDanger", None),
    "secondary": ("btnSecondary", None),
    "ghost": ("btnGhost", None),
}


def button(text, variant="primary", icon="", on_click=None, height=BTN_H,
           tooltip=""):
    """زر موحّد بنظام الألوان: primary/success/warning/danger/secondary/ghost."""
    b = QPushButton((" " + icon + "  " if icon else "") + text)
    name, _ = _VARIANTS.get(variant, _VARIANTS["primary"])
    # primary هو الافتراضي العام في الأنماط — تسميته اختيارية للوضوح
    if variant != "primary":
        b.setObjectName(name)
    b.setCursor(Qt.PointingHandCursor)
    b.setFixedHeight(height)
    b.setFocusPolicy(Qt.StrongFocus)
    if tooltip:
        b.setToolTip(tooltip)
    if on_click is not None:
        b.clicked.connect(on_click)
    return b


def chip(text, kind="info"):
    """وسم صغير (success/warning/danger/info)."""
    c = QLabel(text)
    c.setObjectName("chip")
    c.setProperty("kind", kind)
    return c


def stat_card(label, value, role="", icon="", sub=""):
    """بطاقة معلومة: أيقونة + قيمة بارزة + عنوان + وصف ثانوي (§7)."""
    f = QFrame()
    f.setObjectName("statCard")
    if role:
        f.setProperty("role", role)
    lay = QVBoxLayout(f)
    lay.setContentsMargins(14, 12, 14, 12)
    lay.setSpacing(3)
    top = QHBoxLayout()
    lb = QLabel(label)
    lb.setObjectName("statLbl")
    lb.setWordWrap(True)
    top.addWidget(lb, 1)
    if icon:
        ic = QLabel(icon)
        ic.setObjectName("statIcon")
        top.addWidget(ic, 0, Qt.AlignTop)
    lay.addLayout(top)
    v = QLabel(str(value))
    v.setObjectName("statVal")
    if role:
        v.setProperty("role", role)
    f.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    lay.addWidget(v)
    if sub:
        s = QLabel(sub)
        s.setObjectName("statSub")
        s.setWordWrap(True)
        lay.addWidget(s)
    f._val, f._lbl = v, lb   # توافق مع الكود القديم
    return f


def page_header(title, sub_fr=""):
    """عنوان الصفحة: عربي بارز + سطر فرنسي أسفله (§6)."""
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(0)
    t = QLabel(title)
    t.setObjectName("pageTitle")
    lay.addWidget(t)
    if sub_fr:
        s = QLabel(sub_fr)
        s.setObjectName("pageSubFr")
        lay.addWidget(s)
    return w


def section_card(title="", sub=""):
    """بطاقة قسم: إطار أبيض + عنوان اختياري. تُرجع (frame, layout)."""
    f = QFrame()
    f.setObjectName("sectionCard")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(10)
    if title:
        hdr = QVBoxLayout()
        hdr.setSpacing(0)
        t = QLabel(title)
        t.setObjectName("sectionTitle")
        hdr.addWidget(t)
        if sub:
            s = QLabel(sub)
            s.setObjectName("sectionSub")
            hdr.addWidget(s)
        lay.addLayout(hdr)
    return f, lay


def make_table(headers, stretch_col=None):
    """جدول ERP موحّد: ترويسة فاتحة + حد أزرق + صفوف متناوبة."""
    t = QTableWidget()
    t.setObjectName("erpTable")
    t.setColumnCount(len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setAlternatingRowColors(True)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setSelectionMode(QAbstractItemView.SingleSelection)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.verticalHeader().setVisible(False)
    t.verticalHeader().setDefaultSectionSize(36)
    hdr = t.horizontalHeader()
    hdr.setStretchLastSection(True)
    hdr.setSectionResizeMode(QHeaderView.Interactive)
    if stretch_col is not None and 0 <= stretch_col < len(headers):
        hdr.setSectionResizeMode(stretch_col, QHeaderView.Stretch)
    return t


def button_row(*buttons, stretch=True):
    """صف أزرار موحّد مع مسافات متوازنة."""
    row = QHBoxLayout()
    row.setSpacing(8)
    for b in buttons:
        row.addWidget(b)
    if stretch:
        row.addStretch()
    return row


def dialog_header(icon, title, sub=""):
    """ترويسة نافذة منبثقة: أيقونة + عنوان واضح (§10)."""
    f = QFrame()
    f.setObjectName("dlgHeader")
    lay = QHBoxLayout(f)
    lay.setContentsMargins(16, 12, 16, 12)
    lay.setSpacing(10)
    if icon:
        ic = QLabel(icon)
        ic.setObjectName("dlgIcon")
        lay.addWidget(ic)
    col = QVBoxLayout()
    col.setSpacing(0)
    t = QLabel(title)
    t.setObjectName("dlgTitle")
    col.addWidget(t)
    if sub:
        s = QLabel(sub)
        s.setObjectName("sectionSub")
        col.addWidget(s)
    lay.addLayout(col, 1)
    return f


# ===== رسوم توضيحية SVG مضمّنة (بلا ملفات خارجية) =====
_C = COLORS
_SVG_ATTRS = (
    f'stroke="{_C["primary"]}" fill="none" stroke-width="5" '
    f'stroke-linecap="round" stroke-linejoin="round"'
)
_SVG_SOFT = f'fill="{_C["primary_soft"]}" stroke="none"'
_SVG_SOFT_EDGE = (f'fill="{_C["primary_soft"]}" stroke="{_C["primary"]}" '
                  f'stroke-width="5" stroke-linejoin="round"')
_SVG_MUTED = f'stroke="{_C["text_secondary"]}" fill="none" stroke-width="4" ' \
             f'stroke-linecap="round"'


def _svg_box():
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 140">
  <rect x="30" y="46" width="100" height="72" rx="10" {_SVG_SOFT}/>
  <path d="M30 66 h100 M80 46 v72" {_SVG_ATTRS}/>
  <path d="M55 46 c0 -18 50 -18 50 0" {_SVG_ATTRS}/>
  <circle cx="122" cy="34" r="14" fill="{_C["success"]}" opacity="0.9"/>
  <path d="M116 34 l4 5 8 -10" stroke="#ffffff" fill="none" stroke-width="4"
        stroke-linecap="round" stroke-linejoin="round"/>
</svg>'''


def _svg_receipt():
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 140">
  <path d="M45 22 h70 v96 l-12 -8 -12 8 -11 -8 -12 8 -11 -8 -12 8 z"
        {_SVG_SOFT_EDGE}/>
  <path d="M60 50 h40 M60 68 h40 M60 86 h26" {_SVG_ATTRS}/>
  <circle cx="122" cy="98" r="16" fill="{_C["success"]}"/>
  <path d="M115 98 l5 6 10 -12" stroke="#ffffff" fill="none" stroke-width="4"
        stroke-linecap="round" stroke-linejoin="round"/>
</svg>'''


def _svg_users():
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 140">
  <circle cx="60" cy="48" r="20" {_SVG_SOFT_EDGE}/>
  <path d="M28 112 c0 -22 64 -22 64 0" {_SVG_ATTRS}/>
  <circle cx="112" cy="56" r="16" {_SVG_MUTED}/>
  <path d="M92 112 c0 -18 42 -18 42 0" {_SVG_MUTED}/>
</svg>'''


def _svg_chart():
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 140">
  <path d="M28 116 h108" {_SVG_ATTRS}/>
  <rect x="40" y="74" width="18" height="34" rx="4" fill="{_C["primary"]}" opacity="0.55"/>
  <rect x="70" y="52" width="18" height="56" rx="4" fill="{_C["primary"]}"/>
  <rect x="100" y="34" width="18" height="74" rx="4" fill="{_C["success"]}"/>
  <path d="M40 52 l30 -18 30 12" stroke="{_C["warning"]}" fill="none"
        stroke-width="4" stroke-linecap="round"/>
</svg>'''


def _svg_support():
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 140">
  <path d="M38 78 v-8 a42 42 0 0 1 84 0 v8" {_SVG_ATTRS}/>
  <rect x="26" y="76" width="22" height="34" rx="8" {_SVG_SOFT_EDGE}/>
  <rect x="112" y="76" width="22" height="34" rx="8" {_SVG_SOFT_EDGE}/>
  <path d="M124 110 c0 12 -14 16 -28 16" {_SVG_ATTRS}/>
  <circle cx="92" cy="126" r="5" fill="{_C["primary"]}"/>
</svg>'''


def _svg_sync():
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 140">
  <path d="M40 70 a40 40 0 0 1 70 -28" {_SVG_ATTRS}/>
  <path d="M120 74 a40 40 0 0 1 -70 28" {_SVG_ATTRS}/>
  <path d="M112 26 l0 18 -18 0" {_SVG_ATTRS}/>
  <path d="M48 118 l0 -18 18 0" {_SVG_ATTRS}/>
  <circle cx="80" cy="72" r="10" fill="{_C["warning"]}"/>
</svg>'''


def _svg_search():
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 160 140">
  <circle cx="70" cy="62" r="34" {_SVG_SOFT_EDGE}/>
  <path d="M96 88 l30 30" {_SVG_ATTRS}/>
  <path d="M56 62 h28 M70 48 v28" stroke="{_C["primary"]}" fill="none"
        stroke-width="4" stroke-linecap="round"/>
</svg>'''


_ILLUS = {
    "box": _svg_box,
    "receipt": _svg_receipt,
    "users": _svg_users,
    "chart": _svg_chart,
    "support": _svg_support,
    "sync": _svg_sync,
    "search": _svg_search,
}


def illustration(kind="box", size=128):
    """رسم SVG مضمّن بألوان النظام — بلا اعتماد على صور خارجية."""
    from PySide6.QtSvg import QSvgRenderer
    svg = _ILLUS.get(kind, _svg_box)()
    rend = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    rend.render(p)
    p.end()
    lab = QLabel()
    lab.setPixmap(pm)
    lab.setFixedSize(size, size)
    lab.setAlignment(Qt.AlignCenter)
    return lab


def empty_state(title, sub="", kind="box", action=None):
    """حالة فارغة: رسم + عنوان + وصف + إجراء اختياري (§11)."""
    w = QWidget()
    w.setObjectName("emptyState")
    lay = QVBoxLayout(w)
    lay.setContentsMargins(24, 24, 24, 24)
    lay.setSpacing(8)
    lay.setAlignment(Qt.AlignCenter)
    lay.addWidget(illustration(kind), 0, Qt.AlignCenter)
    t = QLabel(title)
    t.setObjectName("emptyTitle")
    t.setAlignment(Qt.AlignCenter)
    lay.addWidget(t)
    if sub:
        s = QLabel(sub)
        s.setObjectName("emptySub")
        s.setAlignment(Qt.AlignCenter)
        s.setWordWrap(True)
        lay.addWidget(s)
    if action is not None:
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(action)
        row.addStretch()
        lay.addLayout(row)
    return w


def add_card_shadow(card, kind="card"):
    """ظل خفيف للبطاقات المهمة فقط (أداء متوازن)."""
    return apply_shadow(card, kind)
