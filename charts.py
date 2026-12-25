# -*- coding: utf-8 -*-
"""ALASIL POS — رسوم بيانية مضمّنة (Pillow-free, QPainter only).

واجهات فقط: أعمدة (مبيعات7 أيام) + دائرة (توزيع الفئات).
ألوانها من theme.COLORS حصراً — بلا مكتبات خارجية.
"""
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QBrush, QFont, QPainterPath
from PySide6.QtWidgets import QFrame, QSizePolicy, QWidget, QVBoxLayout, QLabel

from theme import COLORS

# ألوان الفئات — من النظام فقط (دورة آمنة)
_SERIES = [
    COLORS["primary"], COLORS["success"], COLORS["warning"],
    COLORS["navy"], COLORS["danger"], COLORS["text_secondary"],
]


class BarChartWidget(QWidget):
    """أعمدة أفقية عمودية بسيطة (مبيعات آخر7 أيام)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("barChart")
        self._labels, self._values = [], []
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_data(self, labels, values):
        self._labels = list(labels)
        self._values = [float(v or 0) for v in values]
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if not self._values or max(self._values) <= 0:
            p.setPen(QColor(COLORS["text_secondary"]))
            f = QFont(); f.setPointSize(10)
            p.setFont(f)
            p.drawText(self.rect(), Qt.AlignCenter, "لا توجد بيانات بعد")
            p.end()
            return
        pad_l, pad_r, pad_t, pad_b = 10, 10, 26, 30
        cw, ch = w - pad_l - pad_r, h - pad_t - pad_b
        vmax = max(self._values) or 1.0
        n = len(self._values)
        slot = cw / max(n, 1)
        bw = min(46.0, slot * 0.52)
        # خط الأساس
        p.setPen(QPen(QColor(COLORS["border"]), 2))
        p.drawLine(pad_l, pad_t + ch, w - pad_r, pad_t + ch)
        f_val = QFont(); f_val.setPointSize(8); f_val.setBold(True)
        f_lbl = QFont(); f_lbl.setPointSize(8)
        for i, v in enumerate(self._values):
            cx = pad_l + slot * i + slot / 2
            bh = (v / vmax) * (ch - 18)
            x = cx - bw / 2
            y = pad_t + ch - bh
            col = QColor(COLORS["primary"] if i < n - 1 else COLORS["success"])
            p.setBrush(QBrush(col))
            p.setPen(Qt.NoPen)
            path = QPainterPath()
            path.addRoundedRect(QRectF(x, y, bw, max(bh, 3)), 5, 5)
            p.drawPath(path)
            # قيمة فوق العمود
            p.setPen(QColor(COLORS["text_secondary"]))
            p.setFont(f_val)
            txt = f"{v:,.0f}"
            p.drawText(QRectF(cx - slot / 2, pad_t - 20, slot, 18),
                       Qt.AlignCenter, txt)
            # تسمية اليوم أسفل
            p.setPen(QColor(COLORS["text_secondary"]))
            p.setFont(f_lbl)
            p.drawText(QRectF(cx - slot / 2, pad_t + ch + 4, slot, 22),
                       Qt.AlignCenter, str(self._labels[i]))
        p.end()


class DonutChartWidget(QWidget):
    """دائرة مجوّفة + مفتاح ألوان (توزيع الفئات)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("donutChart")
        self._items = []  # [(label, value)]
        self.setMinimumHeight(190)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_data(self, items):
        self._items = [(str(l), float(v or 0)) for l, v in items if v]
        self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        total = sum(v for _, v in self._items)
        if not self._items or total <= 0:
            p.setPen(QColor(COLORS["text_secondary"]))
            f = QFont(); f.setPointSize(10)
            p.setFont(f)
            p.drawText(self.rect(), Qt.AlignCenter, "لا توجد بيانات بعد")
            p.end()
            return
        # دائرة يسار + مفتاح يمين (عرض كافٍ لمنع قيم النسب)
        d = min(h - 16, w * 0.42)
        rect = QRectF(8, (h - d) / 2, d, d)
        pen = QPen()
        pen.setWidthF(max(16.0, d * 0.16))
        pen.setCapStyle(Qt.FlatCap)
        start = -90.0
        for i, (lab, v) in enumerate(self._items):
            span = 360.0 * v / total
            pen.setColor(QColor(_SERIES[i % len(_SERIES)]))
            p.setPen(pen)
            p.drawArc(rect, int(start * 16), int(span * 16))
            start += span
        # النص الأوسط — يتكيّف مع السطح (فاتح/ليلي)
        center_col = COLORS["navy"]
        try:
            bg = self.palette().window().color()
            lum = 0.299 * bg.red() + 0.587 * bg.green() + 0.114 * bg.blue()
            if lum < 128:
                center_col = "#E8EEF9"
        except Exception:
            pass
        p.setPen(QColor(center_col))
        f = QFont(); f.setPointSize(9); f.setBold(True)
        p.setFont(f)
        p.drawText(rect, Qt.AlignCenter, f"{int(total)}")
        # المفتاح
        lx = rect.right() + 12
        lw = w - lx - 8
        if lw > 60:
            f_l = QFont(); f_l.setPointSize(8)
            p.setFont(f_l)
            ly = (h - len(self._items) * 22) / 2
            for i, (lab, v) in enumerate(self._items):
                y = ly + i * 22
                p.setBrush(QBrush(QColor(_SERIES[i % len(_SERIES)])))
                p.setPen(Qt.NoPen)
                p.drawRoundedRect(QRectF(lx, y + 4, 12, 12), 3, 3)
                p.setPen(QColor(COLORS["text_secondary"]))
                pct = int(100.0 * v / total)
                # النسبة أولاً ثم الاسم — تمنع قصّ النص عند الضيق
                p.drawText(QRectF(lx + 18, y, lw - 18, 20),
                           Qt.AlignLeft | Qt.AlignVCenter, f"{pct}%  {lab}")
        p.end()


def chart_card(title, chart, legend=""):
    """بطاقة رسم بياني موحّدة (§7/§12 — التقارير)."""
    from ui_kit import section_card
    f, lay = section_card()
    lay.setSpacing(8)
    t = QLabel(title)
    t.setObjectName("chartTitle")
    lay.addWidget(t)
    if legend:
        g = QLabel(legend)
        g.setObjectName("chartLegend")
        lay.addWidget(g)
    lay.addWidget(chart, 1)
    return f
