"""شاشة البيع بالجملة — مبنية على نفس قالب شاشة نقطة البيع.

البنية (كما في POS): عنوان · شريط إجمالي داكن · صف بحث مع زر باركود وعدّاد ·
زبون · تذكرة السلة · عمود مفاتيح (Del/F3/F4/F8/F9).

أُزيلت بطلب المستخدم: شرائح التصنيفات (مواد غذائية، مشروبات، …)
وشبكة بطاقات المنتجات تحتها — الإضافة الآن من خانة البحث مباشرة:
باركود أو اسم + Enter (مع نغمة تأكيد للباركود).
"""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QGridLayout, QTableWidget, QTableWidgetItem, QHeaderView,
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
        self._matches = []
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
        self.search.setPlaceholderText("باركود أو اسم المنتج + Enter للإضافة…")
        self.search.textChanged.connect(self.reload)
        self.search.returnPressed.connect(self.search_return)
        bar.addWidget(self.search, 1)
        self.count_chip = QLabel("0 سطر · 0 منتج")
        self.count_chip.setObjectName("countChip")
        bar.addWidget(self.count_chip)
        ll.addLayout(bar)

        # زبون (بنمط نقطة البيع)
        self.cust = QPushButton("👤  عميل")
        self.cust.setCursor(Qt.PointingHandCursor)
        self.cust.setStyleSheet(
            "color:#1769E8;background:transparent;border:none;text-align:left;font-weight:800;")
        self.cust.clicked.connect(self.main.pick_customer)
        ll.addWidget(self.cust)

        # (أُزيلت شرائح التصنيفات وشبكة بطاقات المنتجات بطلب المستخدم)

        # تذكرة السلة (بنمط تذكرة نقطة البيع — بعرض كامل)
        self.empty_lbl = QLabel("لا توجد عناصر\nامسح الباركود أو اكتب اسم المنتج ثم Enter")
        self.empty_lbl.setObjectName("emptyPos")
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        self.tbl = QTableWidget(0, 5)
        self.tbl.setObjectName("posTicket")
        self.tbl.setHorizontalHeaderLabels(
            ["اسم المنتج", "الكمية", "السعر", "المبلغ", "حذف"])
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
        ll.addWidget(self.ticket_stack, 1)

        root.addWidget(left, 1)

        # عمود المفاتيح (بنمط نقطة البيع)
        right = QWidget()
        right.setObjectName("posKeys")
        right.setMinimumWidth(200)
        right.setStyleSheet("background:transparent;")
        rg = QGridLayout(right)
        rg.setContentsMargins(14, 10, 14, 10)
        rg.setSpacing(8)

        def tile(r, c, t, key, fn, icon="", bar="#1769E8", accent="#1769E8", rs=1, cs=1):
            b = self.main._aronium_btn(t, key, accent, bar, icon)
            b.clicked.connect(fn)
            rg.addWidget(b, r, c, rs, cs)
            return b

        tile(0, 0, "حذف", "Del", self.del_selected, "✕", "#718096")
        tile(0, 1, "بحث", "F3", self.focus_search, "🔍", "#1769E8")
        tile(0, 2, "الكمية", "F4", self.edit_selected_qty, "🔢", "#1769E8")
        tile(0, 3, "سلة جديدة", "F8", self.clear, "＋", "#1769E8")
        tile(1, 0, "إتمام بيع", "F9", self.checkout, "✓", "#16A36A", "#16A36A", 1, 2)
        tile(1, 2, "إلغاء", "", self.clear, "✕", "#DC4545", "#DC4545", 1, 2)

        root.addWidget(right, 0)

        self.reload()

    # ------------------------------------------------------------------ بحث
    def open_barcode_search(self):
        """زر الباركود: يفتح ماسح الهاتف ثم يُركّز خانة البحث
        لمسح القارئ USB (HID) مباشرة — والقراءة الصالحة تُصدر نغمة."""
        self.main.open_phone_scanner()
        self.search.setFocus()
        self.search.selectAll()

    def focus_search(self):
        """F3 — التركيز على خانة البحث."""
        self.search.setFocus()
        self.search.selectAll()

    def _find_matches(self, q):
        """نتائج البحث في الجملة (منتجات بسعر جملة فقط — سلوك الشبكة القديم)."""
        q = (q or "").strip()
        if not q:
            return []
        return [
            p for p in db.fetch_products(None, q)
            if float(p.get("wholesale_price") or 0) > 0
        ]

    def search_return(self):
        """Enter في البحث: إضافة المنتج إلى سلة الجملة.

        ترتيب الحسم: تطابق تام (باركود/sku/اسم) ← نتيجة وحيدة ←
        عدة نتائج → رسالة توضيحية (بلا إضافة خاطئة) · لا شيء → تحذير.
        """
        q = self.search.text().strip()
        if not q:
            self.open_barcode_search()
            return
        matches = self._find_matches(q)
        if not matches:
            QMessageBox.warning(self, "جملة", f"غير موجود: {q}")
            return
        exact = [p for p in matches
                 if str(p.get("barcode") or "").strip() == q
                 or str(p.get("sku") or "").strip() == q
                 or str(p.get("name_ar") or "").strip() == q]
        if len(exact) == 1 or (not exact and len(matches) == 1):
            self.add(exact[0] if exact else matches[0])
            self.search.clear()
            return
        if exact:  # تطابقات تامة متعددة (اسم مكرر)
            QMessageBox.information(
                self, "جملة", f"{len(exact)} نتائج بنفس الاسم — استخدم الباركود")
            return
        QMessageBox.information(
            self, "جملة",
            f"{len(matches)} نتائج — اكتب اسم أدق أو الباركود")

    def reload(self):
        """تحديث العدّاد والنغمات عند كل تغيير في البحث (بلا شبكة منتجات)."""
        self._matches = self._find_matches(self.search.text())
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
        self.count_chip.setText(f"{len(self.cart)} سطر · {len(self._matches)} منتج")

    # ------------------------------------------------------------------ السلة
    def delete_cart_row(self, idx):
        """زر🗑 بجانب السطر: حذف المنتج من سلة الجملة."""
        if 0 <= idx < len(self.cart):
            del self.cart[idx]
            self.refresh()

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

    def _price(self, p):
        wp = p.get("wholesale_price") or 0
        return float(wp) if wp else round(float(p["price"]) * 0.85, 2)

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
            delb = QPushButton("🗑")
            delb.setFixedWidth(38)
            delb.setToolTip("حذف هذا المنتج من السلة")
            delb.setStyleSheet(
                "background:#FDECEC;color:#DC4545;border:1px solid #DC4545;"
                "border-radius:6px;font-weight:800;")
            delb.clicked.connect(lambda _, idx=i: self.delete_cart_row(idx))
            self.tbl.setCellWidget(i, 4, delb)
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
        # TPE (المرحلةD): التحصيل قبل تسجيل فاتورة الجملة — نفس عقد نقطة البيع
        tpe_state, tpe_session, tpe_mgr = "skip", None, None
        if method == "card":
            tpe_state, tpe_session, tpe_mgr = self.main._tpe_collect(total)
            if tpe_state in ("blocked", "aborted"):
                return
        cid = self.main.current_customer["id"] if self.main.current_customer else None
        try:
            inv = db.save_sale(
                self.main.user["id"], self.cart, sub, 0, tax, total, paid, change, method, "wholesale",
                customer_id=cid,
            )
        except ValueError as e:
            if tpe_state == "approved":
                self.main.statusBar().showMessage(
                    "⚠️ الدفعة معتمدة لكن تعذّر حفظ الفاتورة — الدفعة تبقى "
                    "معتمدة غير مرتبطة في قائمة الاسترداد للربط اللاحق "
                    "(السلة محفوظة، لا دفعة جديدة تلقائية).", 15000)
            QMessageBox.warning(self, "جملة", str(e))
            return
        except Exception as e:
            if tpe_state == "approved":
                self.main.statusBar().showMessage(
                    "⚠️ الدفعة معتمدة لكن تعذّر حفظ الفاتورة — الدفعة تبقى "
                    "معتمدة غير مرتبطة في قائمة الاسترداد للربط اللاحق "
                    "(السلة محفوظة، لا دفعة جديدة تلقائية).", 15000)
            QMessageBox.critical(
                self, "جملة",
                f"تعذّر حفظ الفاتورة — لم يتغيّر أي شيء (تراجع كامل):\n{e}")
            return
        # الدين (إن كان آجلاً) سُجِّل داخل معاملة save_sale أعلاه
        if tpe_mgr is not None and tpe_session is not None:
            try:
                tpe_mgr.link_invoice(tpe_session.idempotency_key, inv)
            except Exception as e:
                self.main.statusBar().showMessage(
                    f"⚠️ حُفظت الفاتورة {inv} — وتعذّر ربط عملية الدفع: {e}",
                    12000)
        if tpe_state in ("approved", "offline"):
            db.audit_event(
                "tpe.payment", entity="sales", entity_id=inv,
                user_id=self.main.user.get("id"),
                after={"state": tpe_state, "invoice": inv,
                       "key": getattr(tpe_session, "idempotency_key", None)},
                result="ok")
        QMessageBox.information(self, "جملة", f"تم بيع الجملة\n{inv}")
        sale, items = db.get_sale_by_invoice(inv)
        thermal = bool(getattr(dlg, "thermal_chk", None) and dlg.thermal_chk.isChecked())
        db.set_setting("print_thermal", "1" if thermal else "0")
        if thermal:
            receipt_mod.print_thermal_receipt(
                self, sale, items, self.main.user["display_name"], self.main.lang)
        else:
            receipt_mod.show_and_print(
                self, sale, items, self.main.user["display_name"], self.main.lang)
        self.clear()
        self.main.refresh_products()
        self.main.refresh_stats()
        self.main.reload_sales_table()
        self.reload()
