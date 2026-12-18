"""شاشة البيع بالجملة — مبنية على نفس قالب شاشة نقطة البيع.

البنية (كما في POS): عنوان · شريط إجمالي داكن · صف بحث مع زر باركود وعدّاد ·
زبون · بطاقات المنتجات + تذكرة السلة · عمود مفاتيح (Del/F3/F4/F8/F9).
نغمة تأكيد عند قراءة باركود منتج (مطابقة تامة).
"""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QGridLayout, QTableWidget, QTableWidgetItem, QHeaderView,
    QMessageBox, QFrame, QDialog, QDoubleSpinBox, QStackedWidget,
)

import database as db
import receipt as receipt_mod

ROOT = Path(__file__).resolve().parent


class _Qty(QDialog):
    def __init__(self, name, price, unit, minimum, parent=None):
        super().__init__(parent)
        self.setWindowTitle("كمية الجملة")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"{name}\nسعر الجملة: {price:.2f} د.ج / {unit}\nالحد الأدنى: {minimum}"))
        self.spin = QDoubleSpinBox()
        self.spin.setRange(minimum, 1e7)
        self.spin.setValue(minimum)
        self.spin.setDecimals(3)
        self.spin.setSuffix(" " + unit)
        lay.addWidget(self.spin)
        ok = QPushButton("أضف")
        ok.setObjectName("addBtn")
        ok.clicked.connect(self.accept)
        lay.addWidget(ok)


class WholesalePage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.cart = []
        self.cat_id = 1
        self._shown = 0
        self._last_beep = ""
        self.setLayoutDirection(Qt.LeftToRight)

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 8, 12, 8)
        ll.setSpacing(7)

        # عنوان الصفحة (بنمط نقطة البيع)
        title = QLabel("البيع بالجملة")
        title.setObjectName("posTitle")
        ll.addWidget(title)

        # شريط الإجمالي الداكن: ملخص السلة + الإجمالي ذهبي + المبلغ الكبير
        total_bar = QFrame()
        total_bar.setObjectName("totalBar")
        tbar_lay = QHBoxLayout(total_bar)
        tbar_lay.setContentsMargins(18, 8, 22, 8)
        tbar_lay.setSpacing(12)
        bcol = QVBoxLayout()
        bcol.setSpacing(2)
        self.line_sum = QLabel("لا توجد عناصر")
        self.line_sum.setObjectName("lineSum")
        bcol.addWidget(self.line_sum)
        self.l_tot = QLabel("الإجمالي")
        self.l_tot.setObjectName("totalGold")
        bcol.addWidget(self.l_tot)
        bcol.addStretch()
        tbar_lay.addLayout(bcol)
        tbar_lay.addStretch()
        self.v_tot = QLabel("0.00 د.ج")
        self.v_tot.setObjectName("totalBig")
        self.v_tot.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.v_tot.setMinimumHeight(44)
        tbar_lay.addWidget(self.v_tot)
        ll.addWidget(total_bar)

        # صف البحث: زر الباركود + الخانة + العدّاد (بنمط نقطة البيع)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        bc_btn = QPushButton("▮▮▮")
        bc_btn.setObjectName("scanBtn")
        bc_btn.setFixedWidth(52)
        bc_btn.setToolTip("بحث بالباركود — امسح بالهاتف أو بقارئ USB")
        bc_btn.setCursor(Qt.PointingHandCursor)
        bc_btn.clicked.connect(self.open_barcode_search)
        bar.addWidget(bc_btn)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("بحث جملة بالاسم أو الباركود...")
        self.search.textChanged.connect(self.reload)
        bar.addWidget(self.search, 1)
        self.count_chip = QLabel("0 سطر · 0 منتج")
        self.count_chip.setObjectName("countChip")
        bar.addWidget(self.count_chip)
        ll.addLayout(bar)

        # زبون (بنمط نقطة البيع)
        self.cust = QPushButton("👤  عميل")
        self.cust.setCursor(Qt.PointingHandCursor)
        self.cust.setStyleSheet(
            "color:#1e63d8;background:transparent;border:none;text-align:left;font-weight:800;")
        self.cust.clicked.connect(self.main.pick_customer)
        ll.addWidget(self.cust)

        # تصنيفات الجملة
        self.cat_row = QHBoxLayout()
        ll.addLayout(self.cat_row)

        # المحتوى: بطاقات المنتجات + تذكرة السلة (جدول بنمط نقطة البيع)
        content = QHBoxLayout()
        content.setSpacing(10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.host = QWidget()
        self.grid = QGridLayout(self.host)
        self.grid.setSpacing(8)
        scroll.setWidget(self.host)
        content.addWidget(scroll, 1)

        self.empty_lbl = QLabel("لا توجد عناصر\nاختر منتجاً من البطاقات أو امسح الباركود")
        self.empty_lbl.setObjectName("emptyPos")
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        self.tbl = QTableWidget(0, 4)
        self.tbl.setObjectName("posTicket")
        self.tbl.setHorizontalHeaderLabels(["اسم المنتج", "الكمية", "السعر", "المبلغ"])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.setShowGrid(False)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.ticket_stack = QStackedWidget()
        self.ticket_stack.addWidget(self.empty_lbl)
        self.ticket_stack.addWidget(self.tbl)
        self.ticket_stack.setMinimumWidth(320)
        self.ticket_stack.setMaximumWidth(520)
        content.addWidget(self.ticket_stack, 1)
        ll.addLayout(content, 1)

        root.addWidget(left, 1)

        # عمود المفاتيح (بنمط نقطة البيع)
        right = QWidget()
        right.setObjectName("posKeys")
        right.setMinimumWidth(200)
        right.setStyleSheet("background:transparent;")
        rg = QGridLayout(right)
        rg.setContentsMargins(14, 10, 14, 10)
        rg.setSpacing(8)

        def tile(r, c, t, key, fn, icon="", bar="#4d7fd6", accent="#0a2c66", rs=1, cs=1):
            b = self.main._aronium_btn(t, key, accent, bar, icon)
            b.clicked.connect(fn)
            rg.addWidget(b, r, c, rs, cs)
            return b

        tile(0, 0, "حذف", "Del", self.del_selected, "✕", "#9dbcec")
        tile(0, 1, "بحث", "F3", self.focus_search, "🔍", "#5dade2")
        tile(0, 2, "الكمية", "F4", self.edit_selected_qty, "🔢", "#5dade2")
        tile(0, 3, "سلة جديدة", "F8", self.clear, "＋", "#5dade2")
        tile(1, 0, "إتمام بيع", "F9", self.checkout, "✓", "#059f5a", "#059f5a", 1, 2)
        tile(1, 2, "إلغاء", "", self.clear, "✕", "#c0392b", "#c0392b", 1, 2)

        root.addWidget(right, 0)

        self.rebuild_cats()
        self.reload()

    def open_barcode_search(self):
        """زر الباركود في محرك البحث: يفتح ماسح الهاتف (بنفس زر نقطة البيع)
        ثم يُركّز خانة البحث ليمسح القارئ USB (HID) مباشرة فيها —
        البحث يطابق الباركود والاسم والرمز فوراً، والقراءة الصالحة تُصدر نغمة."""
        self.main.open_phone_scanner()
        self.search.setFocus()
        self.search.selectAll()

    def focus_search(self):
        """F3 — التركيز على خانة البحث."""
        self.search.setFocus()
        self.search.selectAll()

    def del_selected(self):
        """حذف الصنف المحدد من السلة (Del)."""
        r = self.tbl.currentRow()
        if 0 <= r < len(self.cart):
            del self.cart[r]
            self.refresh()

    def edit_selected_qty(self):
        """تعديل كمية الصنف المحدد (F4)."""
        r = self.tbl.currentRow()
        if not (0 <= r < len(self.cart)):
            return
        it = self.cart[r]
        dlg = _Qty(it["name"], it["price"], it["unit"], 0.001, self)
        dlg.spin.setValue(it["qty"])
        if dlg.exec() == QDialog.Accepted:
            it["qty"] = float(dlg.spin.value())
            self.refresh()

    def rebuild_cats(self):
        while self.cat_row.count():
            w = self.cat_row.takeAt(0).widget()
            if w:
                w.deleteLater()
        for c in db.fetch_categories():
            b = QPushButton(c["name_ar"])
            on = c["id"] == self.cat_id
            b.setStyleSheet(
                "background:#2ea44f;color:white;border:1px solid #0a2452;border-radius:4px;padding:8px;font-weight:800;"
                if on else
                "background:#1b58c0;color:#eaf2ff;border:1px solid #0a2452;border-radius:4px;padding:8px;font-weight:800;"
            )
            b.clicked.connect(lambda _, i=c["id"]: self.set_cat(i))
            self.cat_row.addWidget(b)
        self.cat_row.addStretch()

    def set_cat(self, i):
        self.cat_id = i
        self.rebuild_cats()
        self.reload()

    def _price(self, p):
        wp = p.get("wholesale_price") or 0
        return float(wp) if wp else round(float(p["price"]) * 0.85, 2)

    def reload(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        items = [
            p for p in db.fetch_products(self.cat_id, self.search.text())
            if float(p.get("wholesale_price") or 0) > 0
        ]
        self._shown = len(items)
        for i, p in enumerate(items):
            self.grid.addWidget(self._card(p), i // 4, i % 4)
        self._update_counts()
        self._beep_barcode()

    def _beep_barcode(self):
        """نغمة تأكيد عند قراءة باركود منتج (مطابقة تامة فقط — لا أثناء الكتابة)."""
        code = self.search.text().strip()
        if not code:
            self._last_beep = ""
            return
        if code != self._last_beep and db.find_by_barcode(code):
            self._last_beep = code
            self.main.scan_beep()

    def _update_counts(self):
        self.count_chip.setText(f"{len(self.cart)} سطر · {self._shown} منتج")

    def _card(self, p):
        f = QFrame()
        f.setObjectName("productCard")
        fs = getattr(self.main, "font_size", 16)
        f.setFixedSize(180 + max(0, fs - 16), 230 + max(0, fs - 16))
        v = QVBoxLayout(f)
        img = QLabel()
        img.setAlignment(Qt.AlignCenter)
        img.setFixedHeight(90)
        path = ROOT / "assets" / (p.get("image") or "")
        if p.get("image") and path.exists():
            img.setPixmap(QPixmap(str(path)).scaled(140, 85, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            img.setText(p.get("emoji") or "📦")
            img.setStyleSheet("font-size:40px;")
        v.addWidget(img)
        n = QLabel(p["name_ar"])
        n.setObjectName("pName")
        n.setAlignment(Qt.AlignCenter)
        n.setWordWrap(True)
        v.addWidget(n)
        wp = self._price(p)
        mn = float(p.get("wholesale_min") or 5)
        wu = p.get("wholesale_unit") or p.get("unit") or ""
        pr = QLabel(f"جملة {wp:.2f} د.ج / {wu}\nمن {mn:g}")
        pr.setObjectName("pPrice")
        pr.setAlignment(Qt.AlignCenter)
        v.addWidget(pr)
        add = QPushButton("إضافة جملة")
        add.setObjectName("addBtn")
        add.clicked.connect(lambda _, x=p: self.add(x))
        v.addWidget(add)
        return f

    def add(self, product):
        mn = float(product.get("wholesale_min") or 5)
        wp = self._price(product)
        dlg = _Qty(product["name_ar"], wp, product.get("unit") or "قطعة", mn, self)
        if dlg.exec() != QDialog.Accepted:
            return
        qty = float(dlg.spin.value())
        for it in self.cart:
            if it["id"] == product["id"]:
                it["qty"] += qty
                self.refresh()
                return
        self.cart.append({
            "id": product["id"], "name": product["name_ar"], "price": wp,
            "qty": qty, "unit": product.get("unit") or "قطعة",
        })
        self.refresh()

    def refresh(self):
        self.tbl.setRowCount(len(self.cart))
        tot = 0
        for i, it in enumerate(self.cart):
            line = it["price"] * it["qty"]
            tot += line
            self.tbl.setItem(i, 0, QTableWidgetItem(it["name"]))
            self.tbl.setItem(i, 1, QTableWidgetItem(f"{it['qty']:g}"))
            self.tbl.setItem(i, 2, QTableWidgetItem(f"{it['price']:.2f}"))
            self.tbl.setItem(i, 3, QTableWidgetItem(f"{line:,.2f}"))
        tax = tot * db.tax_rate()
        # المبلغ الكبير + ملخص السطر في الشريط الداكن (بنمط نقطة البيع)
        self.v_tot.setText(f"{tot + tax:,.2f} د.ج")
        if self.cart:
            it = self.cart[0]
            s = f"{it['name']} × {it['qty']:g} = {it['price'] * it['qty']:,.2f} د.ج"
            if len(self.cart) > 1:
                s += f"   ·   +{len(self.cart) - 1} صنف آخر"
            self.line_sum.setText(s)
        else:
            self.line_sum.setText("لا توجد عناصر")
        self.ticket_stack.setCurrentIndex(1 if self.cart else 0)
        self._update_counts()

    def clear(self):
        self.cart = []
        self.refresh()

    def checkout(self):
        if not self.cart:
            QMessageBox.information(self, "جملة", "السلة فارغة")
            return
        from main import PayDialog
        sub = sum(i["price"] * i["qty"] for i in self.cart)
        tax = sub * db.tax_rate()
        total = sub + tax
        dlg = PayDialog(total, self.main.lang, self, self.main.current_customer)
        if dlg.exec() != QDialog.Accepted:
            return
        paid, method = dlg.values()
        if method != "credit" and paid + 0.001 < total:
            QMessageBox.warning(self, "جملة", "المبلغ غير كافٍ")
            return
        change = 0.0 if method == "credit" else paid - total
        if method == "credit":
            paid = 0.0
        cid = self.main.current_customer["id"] if self.main.current_customer else None
        try:
            inv = db.save_sale(
                self.main.user["id"], self.cart, sub, 0, tax, total, paid, change, method, "wholesale",
                customer_id=cid,
            )
        except ValueError as e:
            QMessageBox.warning(self, "جملة", str(e))
            return
        if method == "credit" and self.main.current_customer:
            sale, _ = db.get_sale_by_invoice(inv)
            db.add_debt(self.main.current_customer["id"], total, f"جملة {inv}", sale["id"] if sale else None)
        QMessageBox.information(self, "جملة", f"تم بيع الجملة\n{inv}")
        sale, items = db.get_sale_by_invoice(inv)
        receipt_mod.show_and_print(self, sale, items, self.main.user["display_name"], self.main.lang)
        self.clear()
        self.main.refresh_products()
        self.main.refresh_stats()
        self.main.reload_sales_table()
        self.reload()
