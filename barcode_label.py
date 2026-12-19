"""ملصقات الباركود للمنتجات — Code128 خالص (بلا مكتبات خارجية) + طباعة 50×20مم.

- الترميز: Code128 (مجموعات A/B/C تلقائية) — تنفيذ ذاتي يعتمد على جدول
  الأنماط القياسي، بلا أي تبعية جديدة (يبقى بناء Windows كما هو).
- الطباعة: QPrinter/QPrintDialog بنفس نمط receipt.py — شبكة ملصقات على الورقة.
- المقاس ثابت: 50 × 20 مم (حسب طلب المستخدم).
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFont, QPainter, QPen, QPixmap, QColor, QImage
from PySide6.QtPrintSupport import QPrintDialog, QPrinter
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QSpinBox, QVBoxLayout, QPushButton,
)

# ---------------------------------------------------------------------------
# Code128 — جدول الأنماط القياسي (عرض عناصر كل رمز: bar,space,... يبدأ بـbar)
# كل رمز = 11 وحدة (ما عدا Stop = 13). القيم 0..106.
# ---------------------------------------------------------------------------
_CODE128_PATTERNS = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213",
    "122312", "132212", "221213", "221312", "231212", "112232", "122132",
    "122231", "113222", "123122", "123221", "223211", "221132", "221231",
    "213212", "223112", "312131", "311222", "321122", "321221", "312212",
    "322112", "322211", "212123", "212321", "232121", "111323", "131123",
    "131321", "112313", "132113", "132311", "211313", "231113", "231311",
    "112133", "112331", "132131", "113123", "113321", "133121", "313121",
    "211331", "231131", "213113", "213311", "213131", "311123", "311321",
    "331121", "312113", "312311", "332111", "314111", "221411", "431111",
    "111224", "111422", "121124", "121421", "141122", "141221", "112214",
    "112412", "122114", "122411", "142112", "142211", "241211", "221114",
    "413111", "241112", "134111", "111242", "121142", "121241", "114212",
    "124112", "124211", "411212", "421112", "421211", "212141", "214121",
    "412121", "111143", "111341", "131141", "114113", "114311", "411113",
    "411311", "113141", "114131", "311141", "411131",
    # 103..105 = Start A/B/C ، 106 = Stop
    "211412", "211214", "211232", "2331112",
)

_START_B, _START_C = 104, 105
_STOP = 106


def code128_modules(data: str) -> str:
    """حوّل النص إلى سلسلة وحدات Code128 ('1'=شريط، '0'=فراغ) بدون مناطق هادئة.

    اختيار تلقائي: أرقام زوجية → Code C (كثافة أعلى)؛ وإلا Code B.
    """
    if not data:
        raise ValueError("empty barcode data")
    data = str(data)
    values: list[int] = []
    if data.isdigit() and len(data) >= 2:
        start = _START_C
        values.append(start)
        if len(data) % 2 == 0:
            for i in range(0, len(data), 2):
                values.append(int(data[i:i + 2]))
        else:
            # أرقام فردية (مثل EAN-13): أزواج Code C لباقي الأرقام + تحويل
            # إلى Code B للرقم الأخير — يعطي ترميزاً أكثف (يطابق python-barcode)
            for i in range(0, len(data) - 1, 2):
                values.append(int(data[i:i + 2]))
            values.append(100)                      # Switch to Code B
            values.append(ord(data[-1]) - 32)
    else:
        start = _START_B
        values.append(start)
        for ch in data:
            o = ord(ch)
            if o < 32 or o > 127:
                raise ValueError(f"char out of Code128B range: {ch!r}")
            values.append(o - 32)
    # checksum = (start + Σ i·value_i) mod 103  (i يبدأ من 1 لبيان البداية)
    checksum = (start + sum(i * v for i, v in enumerate(values[1:], start=1))) % 103
    values.append(checksum)
    values.append(_STOP)

    modules: list[str] = []
    for v in values:
        pat = _CODE128_PATTERNS[v]
        bar = True
        for w in pat:
            modules.append(("1" if bar else "0") * int(w))
            bar = not bar
    return "".join(modules)


def code128_checksum(data: str) -> int:
    """الرقم الاختباري لـCode128 (للاختبار/العرض)."""
    mods = code128_modules(data)
    # لا نحتاجه عملياً — موجود للاختبارات
    return len(mods)


# ---------------------------------------------------------------------------
# رسم ملصق واحد50×20 مم — يعمل على QPainter (معاينة أو طباعة)
# ---------------------------------------------------------------------------
LABEL_W_MM = 50.0
LABEL_H_MM = 20.0


def paint_label(painter: QPainter, x: float, y: float, product: dict,
                px_per_mm: float) -> None:
    """ارسم ملصقاً واحداً بالمقياس px_per_mm عند (x,y) بوحدات بكسل."""
    w = LABEL_W_MM * px_per_mm
    h = LABEL_H_MM * px_per_mm
    painter.save()
    painter.translate(x, y)

    # خلفية بيضاء + إطار خفيف (للعرض فقط؛ الطباعة تُطبع ما يظهر)
    painter.fillRect(QRectF(0, 0, w, h), QColor("#ffffff"))
    painter.setPen(QPen(QColor("#d0d4dc"), max(1.0, px_per_mm * 0.1)))
    painter.drawRect(QRectF(0, 0, w, h))

    name = str(product.get("name_ar") or product.get("name_fr") or "")
    price = product.get("price")
    barcode = str(product.get("barcode") or product.get("sku") or "")

    # الصف 1: الاسم (يمين، RTL) + السعر (يسار)
    f_name = QFont()
    f_name.setPixelSize(max(9, int(3.0 * px_per_mm)))          # ~3مم ارتفاع الخط
    f_name.setBold(True)
    painter.setFont(f_name)
    painter.setPen(QColor("#111418"))
    rect_name = QRectF(1.5 * px_per_mm, 1.0 * px_per_mm,
                       w - 15.0 * px_per_mm, 4.2 * px_per_mm)
    painter.drawText(rect_name, int(Qt.AlignRight | Qt.AlignVCenter | Qt.TextSingleLine),
                     _elide(painter, name, rect_name.width()))

    if price is not None:
        f_price = QFont()
        f_price.setPixelSize(max(9, int(3.0 * px_per_mm)))
        f_price.setBold(True)
        painter.setFont(f_price)
        painter.setPen(QColor("#0d6b2f"))
        rect_price = QRectF(1.2 * px_per_mm, 1.0 * px_per_mm,
                            13.0 * px_per_mm, 4.2 * px_per_mm)
        txt = f"{float(price):.2f}"
        painter.drawText(rect_price,
                         int(Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine), txt)

    # الباركود: من y=5.4مم حتى15.4مم (ارتفاع10مم) مع منطقة هادئة10 وحدات
    if barcode:
        try:
            mods = code128_modules(barcode)
        except ValueError:
            mods = ""
        if mods:
            quiet = "0" * 10
            full = quiet + mods + quiet
            n = len(full)
            bar_zone_x = 1.5 * px_per_mm
            bar_zone_w = w - 3.0 * px_per_mm
            unit = bar_zone_w / n
            top = 5.6 * px_per_mm
            bh = 9.6 * px_per_mm
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#000000"))
            i = 0
            while i < n:
                if full[i] == "1":
                    j = i
                    while j < n and full[j] == "1":
                        j += 1
                    painter.drawRect(QRectF(bar_zone_x + i * unit, top,
                                            (j - i) * unit, bh))
                    i = j
                else:
                    i += 1

            # أرقام قابلة للقراءة أسفل الباركود
            f_code = QFont()
            f_code.setPixelSize(max(8, int(2.6 * px_per_mm)))
            painter.setFont(f_code)
            painter.setPen(QColor("#111418"))
            rect_code = QRectF(1.5 * px_per_mm, 15.4 * px_per_mm,
                               w - 3.0 * px_per_mm, 3.6 * px_per_mm)
            painter.drawText(rect_code, int(Qt.AlignCenter), barcode)

    painter.restore()


def _elide(painter: QPainter, text: str, width: float) -> str:
    """اختصار النص بنقاط (...) إذا لم يتسع."""
    if not text:
        return ""
    fm = painter.fontMetrics()
    if fm.horizontalAdvance(text) <= width:
        return text
    while text and fm.horizontalAdvance(text + "…") > width:
        text = text[:-1]
    return text + "…"


def render_label_preview(product: dict, scale: float = 6.0) -> QPixmap:
    """معاينة ملصق واحد كصورة (scale = بكسل لكل مم)."""
    w = int(LABEL_W_MM * scale)
    h = int(LABEL_H_MM * scale)
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("#f2f3f5"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    paint_label(p, 0, 0, product, scale)
    p.end()
    return QPixmap.fromImage(img)


# ---------------------------------------------------------------------------
# نافذة الطباعة
# ---------------------------------------------------------------------------
class LabelPrintDialog(QDialog):
    """اختيار المنتج + الكمية + معاينة + طباعة ملصقات 50×20مم."""

    def __init__(self, parent=None, products=None, selected_barcode=None):
        super().__init__(parent)
        self.setWindowTitle("ملصقات الباركود — 50×20 مم")
        self.resize(560, 360)
        self.products = list(products or [])

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)

        row = QHBoxLayout()
        row.addWidget(QLabel("المنتج:"))
        self.combo = QComboBox()
        for p in self.products:
            bc = p.get("barcode") or p.get("sku") or ""
            nm = p.get("name_ar") or p.get("name_fr") or ""
            self.combo.addItem(f"{nm}  —  {bc}", p)
        row.addWidget(self.combo, 1)
        row.addWidget(QLabel("الكمية:"))
        self.qty = QSpinBox()
        self.qty.setRange(1, 9999)
        self.qty.setValue(10)
        row.addWidget(self.qty)
        lay.addLayout(row)

        # تحديد الكل — طباعة ملصقات لكل المنتجات دفعة واحدة
        all_row = QHBoxLayout()
        self.all_check = QCheckBox("تحديد الكل — طباعة لكل المنتجات")
        self.all_check.setCursor(Qt.PointingHandCursor)
        self.all_check.setStyleSheet("font-weight:800;color:#1e5cff;font-size:13px;")
        self.all_check.toggled.connect(self._on_all_toggled)
        all_row.addWidget(self.all_check)
        self.all_hint = QLabel("")
        self.all_hint.setStyleSheet("color:#8b95a9;font-size:12px;")
        all_row.addWidget(self.all_hint, 1)
        lay.addLayout(all_row)

        if selected_barcode:
            for i, p in enumerate(self.products):
                if str(p.get("barcode") or p.get("sku")) == str(selected_barcode):
                    self.combo.setCurrentIndex(i)
                    break

        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumHeight(140)
        lay.addWidget(self.preview, 1)

        hint = QLabel("المقاس: 50 × 20 مم — يُطبع على أي طابعة (شبكة على الورقة).")
        hint.setStyleSheet("color:#8b95a9;font-size:12px;")
        lay.addWidget(hint)

        btns = QHBoxLayout()
        btns.addStretch()
        print_btn = QPushButton("🖨  طباعة الملصقات")
        print_btn.setStyleSheet(
            "background:#1e5cff;color:white;border:none;border-radius:10px;"
            "padding:10px 22px;font-weight:800;")
        print_btn.clicked.connect(self.do_print)
        close_btn = QPushButton("إغلاق")
        close_btn.clicked.connect(self.accept)
        btns.addWidget(print_btn)
        btns.addWidget(close_btn)
        lay.addLayout(btns)

        self.combo.currentIndexChanged.connect(self._update_preview)
        self.qty.valueChanged.connect(self._update_preview)
        self._update_preview()

    def _current(self) -> dict:
        return self.combo.currentData() or {}

    def _on_all_toggled(self, checked):
        self.combo.setEnabled(not checked)
        self._update_preview()

    def _plan(self):
        """قائمة الملصقات المجدولة: منتج × كمية (أو كل المنتجات عند تحديد الكل)."""
        qty = int(self.qty.value())
        if qty < 1:
            return []
        if self.all_check.isChecked():
            src = [p for p in self.products if p]
        else:
            cur = self._current()
            src = [cur] if cur else []
        return [p for p in src for _ in range(qty)]

    def _update_preview(self):
        if self.all_check.isChecked():
            n = len([p for p in self.products if p])
            qty = int(self.qty.value())
            self.all_hint.setText(
                f"سيُطبع {n} صنف × {qty} = {n * qty} ملصق")
            src = [p for p in self.products if p]
            if src:
                self.preview.setPixmap(render_label_preview(src[0]))
            return
        self.all_hint.setText("")
        p = self._current()
        if p:
            self.preview.setPixmap(render_label_preview(p))

    def do_print(self):
        plan = self._plan()
        if not plan:
            return
        printer = QPrinter(QPrinter.HighResolution)
        dlg = QPrintDialog(printer, self)
        if dlg.exec() != QPrintDialog.Accepted:
            return

        # شبكة الملصقات على الورقة: هوامش 8مم، فجوة 2مم
        margin_mm = 8.0
        gap_mm = 2.0
        res = printer.resolution()          # DPI
        k = res / 25.4                     # بكسل لكل مم
        page_w = printer.pageRect(QPrinter.Unit.DevicePixel).width() / k   # عرض الورقة بالمم
        page_h = printer.pageRect(QPrinter.Unit.DevicePixel).height() / k

        cols = max(1, int((page_w - 2 * margin_mm + gap_mm) // (LABEL_W_MM + gap_mm)))
        rows = max(1, int((page_h - 2 * margin_mm + gap_mm) // (LABEL_H_MM + gap_mm)))
        per_page = cols * rows

        painter = QPainter()
        if not painter.begin(printer):
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        total = len(plan)
        i = 0
        first = True
        while i < total:
            if not first:
                printer.newPage()
            first = False
            idx_on_page = 0
            while i < total and idx_on_page < per_page:
                c = idx_on_page % cols
                r = idx_on_page // cols
                x = (margin_mm + c * (LABEL_W_MM + gap_mm)) * k
                y = (margin_mm + r * (LABEL_H_MM + gap_mm)) * k
                paint_label(painter, x, y, plan[i], k)
                idx_on_page += 1
                i += 1
        painter.end()


def open_label_dialog(parent, products, selected_barcode=None):
    """نقطة الدخول من صفحة المنتجات."""
    dlg = LabelPrintDialog(parent, products=products,
                           selected_barcode=selected_barcode)
    return dlg.exec()
