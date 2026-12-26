#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ALASIL POS — واجهة نقاط بيع احترافية"""

import sys
from datetime import datetime
import time
from pathlib import Path

import wa_reminder as wa
from urllib.parse import quote

from PySide6.QtCore import Qt, QTimer, QSize, QLocale, QDate
from PySide6.QtGui import QFont, QColor, QPalette, QIcon, QPixmap, QPainter, QLinearGradient, QShortcut, QKeySequence, QCursor, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QLineEdit, QFrame, QScrollArea, QGridLayout, QStackedWidget,
    QTableWidget, QTableWidgetItem, QHeaderView, QDialog, QFormLayout,
    QDoubleSpinBox, QSpinBox, QComboBox, QMessageBox, QSplitter, QSizePolicy, QDateEdit,
    QListWidget, QListWidgetItem, QSlider, QFileDialog, QToolButton, QMenu, QGroupBox, QCheckBox,
    QGraphicsDropShadowEffect, QProgressBar,
)

import database as db
import license as license_mod
from i18n import TEXTS
import receipt as receipt_mod
import scanner_server
from customer_card import CardDialog
from spec_office import PhotoOffice, resolve_img
from erp_pages import AdminHub
from wholesale_page import WholesalePage
from calculator import Calculator
# إعدادات TPE (المرحلة3B) — ConfigStore فقط: بلا اتصال ولا بروتوكول
from payment_terminal import ConfigStore, ConfigError, PTERM_DEFAULTS, PaymentStatus
from payment_terminal import registry as pt_registry
from payment_terminal import checkout as tpe_checkout

ROOT = Path(__file__).resolve().parent
UI = {"font": 13}


def money(v, lang="ar"):
    s = f"{v:,.2f}"
    return f"{s} د.ج" if lang == "ar" else f"{s} DA"


class ProductCard(QFrame):
    def __init__(self, product, lang, on_add):
        super().__init__()
        self.setObjectName("productCard")
        fs = UI.get("font", 13)
        self.setFixedSize(154 + max(0, fs - 11), 214 + max(0, fs - 11))
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.product = product
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(3)

        img_wrap = QWidget()
        img_wrap.setFixedHeight(86)
        iw = QVBoxLayout(img_wrap)
        iw.setContentsMargins(0, 0, 0, 0)
        img_lab = QLabel()
        img_lab.setAlignment(Qt.AlignCenter)
        img_lab.setFixedHeight(82)
        img_path = ROOT / "assets" / (product.get("image") or "")
        if product.get("image") and img_path.exists():
            pix = QPixmap(str(img_path)).scaled(120, 80, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            img_lab.setPixmap(pix)
        else:
            img_lab.setText(product.get("emoji") or "📦")
            img_lab.setStyleSheet("font-size:40px;")
        iw.addWidget(img_lab)
        lay.addWidget(img_wrap)

        # C2+C3: مقارنة أرصدة رقمية (لا نصية) بهامش دقة 1e-6 + عرض الكسر كما هو.
        try:
            stock = float(product.get("stock") or 0)
        except (TypeError, ValueError):
            stock = 0.0
        if stock <= 5 + 1e-6:
            btxt = f"{stock:g} فقط" if lang == "ar" else f"{stock:g}"
            bcol = "#E9A23B"
        else:
            btxt = "متوفر" if lang == "ar" else "Dispo"
            bcol = "#16A36A"
        badge = QLabel(btxt, self)
        badge.setStyleSheet(
            f"background:{bcol};color:white;border-radius:11px;padding:3px 8px;font-size:11px;font-weight:800;"
        )
        badge.adjustSize()
        badge.move(12, 12)
        badge.raise_()

        name = product["name_ar"] if lang == "ar" else product["name_fr"]
        nl = QLabel(name)
        nl.setObjectName("pName")
        nl.setWordWrap(True)
        nl.setAlignment(Qt.AlignCenter)
        lay.addWidget(nl)

        pl = QLabel(f"{product['price']:.2f} د.ج" if lang == "ar" else f"{product['price']:.2f} DA")
        pl.setObjectName("pPrice")
        pl.setAlignment(Qt.AlignCenter)
        lay.addWidget(pl)

        add = QPushButton("🛒  إضافة للسلة" if lang == "ar" else "Ajouter")
        add.setObjectName("addBtn")
        add.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(lambda: on_add(product))
        lay.addWidget(add)


class PayDialog(QDialog):
    def __init__(self, total, lang, parent=None, customer=None):
        super().__init__(parent)
        self.lang = lang
        t = TEXTS[lang]
        self.setWindowTitle(t["pay"])
        self.setLayoutDirection(Qt.RightToLeft if lang == "ar" else Qt.LeftToRight)
        self.setMinimumWidth(380)
        self.method = "cash"
        self.paid = total
        self.customer = customer
        lay = QVBoxLayout(self)
        ttl = QLabel(money(total, lang))
        ttl.setStyleSheet("font-size:28px;font-weight:800;color:#142B4A;")
        ttl.setAlignment(Qt.AlignCenter)
        lay.addWidget(ttl)

        row = QHBoxLayout()
        methods = [("cash", t["cash"]), ("card", t["card"]), ("mixed", t["mixed"])]
        if customer:
            methods.append(("credit", "آجل / دين"))
        for key, lab in methods:
            b = QPushButton(lab)
            b.setCheckable(True)
            b.setChecked(key == "cash")
            b.setStyleSheet("QPushButton{padding:10px;border-radius:10px;background:#E9F1FE;font-weight:700;} QPushButton:checked{background:#1769E8;color:#ffffff;}")
            b.clicked.connect(lambda _, k=key: setattr(self, "method", k))
            row.addWidget(b)
        lay.addLayout(row)

        self.spin = QDoubleSpinBox()
        self.spin.setRange(0, 1_000_000)
        self.spin.setDecimals(2)
        self.spin.setValue(total)
        self.spin.setPrefix("")
        self.spin.setSuffix(" د.ج" if lang == "ar" else " DA")
        self.spin.setStyleSheet("font-size:18px;padding:8px;")
        lay.addWidget(QLabel(t["paid"]))
        lay.addWidget(self.spin)

        self.chg = QLabel("")
        self.chg.setAlignment(Qt.AlignCenter)
        self.chg.setStyleSheet("font-size:16px;color:#16A36A;font-weight:700;")
        lay.addWidget(self.chg)
        self.spin.valueChanged.connect(lambda v: self.chg.setText(t["change"] + ": " + money(max(0, v - total), lang)))
        self.spin.valueChanged.emit(self.spin.value())

        # خيار طباعة فاتورة حرارية شريطية (80مم) — يُحفظ لاختيار لاحق
        self.thermal_chk = QCheckBox(
            "🖨  طباعة حرارية شريطية (80 مم)" if lang == "ar"
            else "🖨  Reçu thermique (80 mm)")
        self.thermal_chk.setChecked(
            db.get_setting("print_thermal", "0") == "1")
        self.thermal_chk.setStyleSheet(
            "font-weight:800;color:#718096;padding:6px;font-size:13px;")
        lay.addWidget(self.thermal_chk)

        ok = QPushButton(t["confirm"])
        ok.setObjectName("payBtn")
        ok.setStyleSheet("background:#16A36A;color:white;border:none;border-radius:12px;padding:12px;font-size:16px;font-weight:800;")
        ok.clicked.connect(self.accept)
        lay.addWidget(ok)

    def values(self):
        return self.spin.value(), self.method


class TpePayDialog(QDialog):
    """تحصيل دفعة TPE **قبل** تسجيل الفاتورة (المرحلةD).

    · write-ahead: الجلسة تُكتب قبل أي اتصال (TerminalManager)
    · موافقة فقط = بيع · أي حالة أخرى = لا بيع (السلة تبقى كما هي)
    · مجهول/مهلة: استعلام قبل أي إعادة — لا إعادة إرسال تلقائية أبداً
    · يدوي: قرار مشغّل بمرجع تفويض (APPROVED يتطلب auth_code)
    · «بيع غير متصل»: تجاوز **صريح** لتسجيل بطاقة بلا جهاز (سلوك اليوم
      القديم — غير صامت ولا افتراضي) — لا ينشئ جلسة دفع أبداً
    · لا حقول بطاقة إطلاقاً (PCI DSS بالتصميم)
    """

    def __init__(self, total, lang, cfg, manager, parent=None):
        super().__init__(parent)
        self.lang = lang
        self.cfg = cfg
        self.mgr = manager
        self.total = float(total)
        self.request = tpe_checkout.make_request(self.total, cfg)
        self.session = None          # ناتج العملية (APPROVED/DECLINED/UNKNOWN…)
        self.offline = False         # تجاوز صريح: بيع بلا جهاز
        ar = (lang != "fr")
        self.setWindowTitle("دفع عبر TPE · Paiement TPE")
        self.setLayoutDirection(Qt.RightToLeft if ar else Qt.LeftToRight)
        self.setMinimumWidth(470)
        lay = QVBoxLayout(self)
        amt = QLabel(money(self.total, lang))
        amt.setStyleSheet("font-size:26px;font-weight:800;color:#142B4A;")
        amt.setAlignment(Qt.AlignCenter)
        lay.addWidget(amt)
        who = QLabel(f"{manager.adapter.display_name} · "
                     f"{cfg.get('pterm.adapter')} · {cfg.get('pterm.currency')}")
        who.setAlignment(Qt.AlignCenter)
        who.setStyleSheet("color:#718096;font-weight:700;")
        lay.addWidget(who)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("font-weight:700;color:#718096;")
        lay.addWidget(self.status)
        self.form_box = QVBoxLayout()
        lay.addLayout(self.form_box)
        self.btn_row = QHBoxLayout()
        lay.addLayout(self.btn_row)
        self.offline_btn = QPushButton(
            "بيع بطاقة بدون تسجيل جهاز (غير متصل)" if ar
            else "Vente carte sans terminal (hors ligne)")
        self.offline_btn.setStyleSheet(
            "color:#E9A23B;font-weight:700;background:#142B4A;"
            "border:1px solid #E9A23B;border-radius:8px;padding:8px;")
        self.offline_btn.clicked.connect(self._offline)
        lay.addWidget(self.offline_btn)
        note = QLabel(
            "بلا جهاز: لا تأكيد بنكي — المخاطرة على التاجر (بيع مسجَّل فقط)."
            if ar else "Sans terminal : aucune confirmation bancaire — "
                       "risque marchand.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#718096;font-size:12px;")
        lay.addWidget(note)
        close = QPushButton("إلغاء · Annuler")
        close.clicked.connect(self.reject)
        lay.addWidget(close)
        if manager.adapter.payment_source == "manual":
            self._build_manual()
        else:
            self._build_device()
            # البدء التلقائي لجهاز عند الفتح (لا ضغط إضافي) — بعد دخول
            # حلقة الأحداث (accept() قبل exec() لا يُغلق النافذة)
            QTimer.singleShot(0, self._start_device)

    # —— أدوات ——
    def _clear_row(self):
        while self.btn_row.count():
            item = self.btn_row.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _btn(self, label, slot, accent="#E9F1FE"):
        b = QPushButton(label)
        b.setStyleSheet(f"background:{accent};font-weight:800;border-radius:8px;"
                        "padding:10px;color:#142B4A;")
        b.clicked.connect(slot)
        self.btn_row.addWidget(b)
        return b

    def _fail(self, msg):
        self.status.setStyleSheet("color:#DC4545;font-weight:700;")
        self.status.setText(msg)

    # —— جهاز (محاكي/مستقبلي) ——
    def _build_device(self):
        self._clear_row()
        self._btn("بدء الدفع · Démarrer", self._start_device, "#16A36A")

    def _start_device(self):
        self.status.setStyleSheet("color:#718096;font-weight:700;")
        self.status.setText("جارٍ تنفيذ العملية… / Exécution…")
        QApplication.processEvents()
        try:
            session = self.mgr.purchase(self.request)
        except Exception as e:
            self._fail(f"خطأ: {e}")
            return
        self._show_session(session)

    def _show_session(self, session):
        self.session = session
        st = session.status
        detail = f" — {session.message}" if session.message else ""
        self._clear_row()
        if st is PaymentStatus.APPROVED:
            self.status.setStyleSheet("color:#16A36A;font-weight:800;")
            self.status.setText(f"✅ تمت الموافقة · Approuvé{detail}")
            self.accept()
            return
        if st is PaymentStatus.DECLINED:
            self._fail(f"مرفوض · Refusé{detail}")
            self._btn("إعادة المحاولة · Réessayer", self._retry_new, "#DC4545")
        elif session.retryable and not session.sent:
            self._fail(f"فشل قبل أي إرسال · Échec avant envoi{detail}")
            self._btn("إعادة المحاولة · Réessayer", self._retry_same, "#DC4545")
        else:
            self.status.setStyleSheet("color:#E9A23B;font-weight:700;")
            self.status.setText(
                "⚠️ نتيجة مجهولة — لا إعادة إرسال. استعلم أو ألغِ "
                "(تبقى تُراجع عند التشغيل).\n"
                f"Inconnu · aucune reprise automatique{detail}")
            self._btn("استعلام · Interroger", self._query, "#FEF4E6")
        self._btn("إلغاء · Annuler", self.reject)

    def _retry_new(self):
        self.request = tpe_checkout.make_request(self.total, self.cfg)
        self._start_device()

    def _retry_same(self):
        self._start_device()

    def _query(self):
        try:
            session = self.mgr.query(self.request.idempotency_key)
        except Exception as e:
            self._fail(f"استعلام فاشل · Échec requête: {e}")
            self._btn("إلغاء · Annuler", self.reject)
            return
        self._show_session(session)

    # —— قرار يدوي (manual) ——
    def _build_manual(self):
        self.m_confirm = QPushButton("تأكيد · Confirmer")
        self.m_confirm.setCheckable(True)
        self.m_confirm.setChecked(True)
        self.m_decline = QPushButton("رفض · Refuser")
        self.m_decline.setCheckable(True)
        row = QHBoxLayout()
        for b in (self.m_confirm, self.m_decline):
            b.setStyleSheet("padding:8px;border-radius:8px;background:#E9F1FE;"
                           "font-weight:800;color:#142B4A;")
            b.clicked.connect(lambda _=False, btn=b: self._manual_toggle(btn))
            row.addWidget(b)
        self.form_box.addLayout(row)
        self.m_auth = QLineEdit()
        self.m_auth.setPlaceholderText(
            "مرجع التفويض (إلزامي للتأكيد) · Réf. d'authentification")
        self.form_box.addWidget(self.m_auth)
        self.m_reason = QLineEdit()
        self.m_reason.setPlaceholderText("سبب الرفض · Motif du refus")
        self.form_box.addWidget(self.m_reason)
        self._btn("تسجيل القرار · Enregistrer", self._manual_decide, "#16A36A")

    def _manual_toggle(self, btn):
        other = self.m_decline if btn is self.m_confirm else self.m_confirm
        btn.setChecked(True)
        other.setChecked(False)

    def _manual_decide(self):
        key = self.request.idempotency_key
        #1) write-ahead: صف العملية يُكتب أولاً (المعايرة لا تُعرض — ERROR
        #    مؤقت سليم يُستبدل بالقرار الدائم في الخطوة2)
        try:
            self.mgr.purchase(self.request)
        except Exception as e:
            self._fail(f"خطأ في التسجيل المسبق: {e}")
            return
        #2) القرار الدائم — يُحفظ في المتجر قبل أي انقطاع
        try:
            if self.m_confirm.isChecked():
                auth = self.m_auth.text().strip()
                if not auth:
                    self._fail("مرجع التفويض إلزامي لتأكيد الدفع · "
                               "Réf. obligatoire pour confirmer.")
                    return
                self.session = self.mgr.register_manual_decision(
                    key, PaymentStatus.APPROVED, auth_code=auth,
                    message="دفع يدوي بمرجع تفويض")
            else:
                reason = self.m_reason.text().strip() or "رفض يدوي"
                self.session = self.mgr.register_manual_decision(
                    key, PaymentStatus.DECLINED, message=reason)
        except Exception as e:
            self._fail(f"خطأ في القرار: {e}")
            return
        if self.session.status is PaymentStatus.APPROVED:
            self.accept()
        else:
            self._fail("سُجّل الرفض — لن يُسجَّل البيع · Refus enregistré.")

    def _offline(self):
        """تجاوز صريح: تسجيل بطاقة بلا جهاز (سلوك اليوم القديم) — بلا جلسة."""
        self.offline = True
        self.session = None
        self.accept()


class QtyDialog(QDialog):
    def __init__(self, product, lang="ar", parent=None):
        super().__init__(parent)
        self.setWindowTitle("الكمية")
        unit = product.get("unit") or "قطعة"
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"{product.get('name_ar') or product.get('name_fr')}\nالسعر: {product['price']:.2f} د.ج / {unit}"))
        self.spin = QDoubleSpinBox()
        dec = db.unit_is_decimal(unit)
        self.spin.setDecimals(3 if dec else 0)
        self.spin.setRange(0.001 if dec else 1, 1e7)
        self.spin.setSingleStep(0.1 if dec else 1)
        self.spin.setValue(1.0 if not dec else 1.0)
        self.spin.setSuffix("  " + unit)
        self.spin.setStyleSheet("font-size:20px;padding:10px;")
        lay.addWidget(self.spin)
        ok = QPushButton("أضف للسلة")
        ok.setStyleSheet("background:#1769E8;color:#ffffff;padding:10px;border-radius:10px;font-weight:800;")
        ok.clicked.connect(self.accept)
        lay.addWidget(ok)

    def qty(self):
        return float(self.spin.value())


class ActivationWindow(QWidget):
    def __init__(self, on_ok):
        super().__init__()
        self.on_ok = on_ok
        self.setWindowTitle("تفعيل ALASIL POS")
        pal = self.palette()
        pal.setColor(QPalette.Window, QColor("#1769E8"))
        self.setAutoFillBackground(True)
        self.setPalette(pal)
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        t = QLabel("تفعيل البرنامج")
        t.setStyleSheet("color:white;font-size:28px;font-weight:800;")
        t.setAlignment(Qt.AlignCenter)
        s = QLabel("أدخل كود التفعيل الذي وصلك من البائع")
        s.setStyleSheet("color:#D8E8FF;")
        s.setAlignment(Qt.AlignCenter)
        self.code = QLineEdit()
        self.code.setPlaceholderText("AL2.XXXXX.XXXXX")
        self.code.setMinimumWidth(420)
        self.code.setStyleSheet("padding:12px;font-size:16px;border-radius:10px;")
        self.err = QLabel("")
        self.err.setStyleSheet("color:#DC4545;")
        self.err.setAlignment(Qt.AlignCenter)
        btn = QPushButton("تفعيل")
        btn.setStyleSheet("background:#16A36A;color:white;border:none;border-radius:12px;padding:12px 28px;font-weight:800;")
        btn.clicked.connect(self.go)
        lay.addStretch()
        lay.addWidget(t)
        lay.addWidget(s)
        lay.addWidget(self.code, 0, Qt.AlignCenter)
        lay.addWidget(self.err)
        lay.addWidget(btn, 0, Qt.AlignCenter)
        lay.addStretch()

    def go(self):
        ok, msg = license_mod.activate(self.code.text())
        if ok:
            # قيد تدقيق التفعيل (لا يُسجَّل الكود — فقط الحدث والنتيجة)
            db.audit_event(
                "license.activate", entity="license",
                after={"machine": license_mod.machine_id(),
                       "status": (license_mod.activation_status() or {}).get("status")},
                result="ok")
            QMessageBox.information(
                self,
                "تم التفعيل",
                f"{msg}\n\nالبرنامج مفتوح الآن بدون قيود."
            )
            self.on_ok()
        else:
            self.err.setText(msg)


def open_whatsapp(url):
    """يفتح رابط واتساب wa.me في المتصفح أو تطبيق واتساب."""
    import webbrowser
    webbrowser.open(url)


class ActivationRequestDialog(QDialog):
    """نموذج طلب تفعيل — يرسل بيانات الجهاز إلى البائع عبر واتساب."""

    WHATSAPP_NUMBER = "213772874722"  # 0772874722 بالصيغة الدولية (+213)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("طلب تفعيل برنامج ALASIL POS")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)

        intro = QLabel(
            "املأ معلوماتك واضغط «إرسال الطلب» — تُفتح واتساب برسالة جاهزة "
            "للبائع (تضغط أنت زر الإرسال داخل واتساب لإتمام الطلب)."
        )
        intro.setWordWrap(True)
        lay.addWidget(intro)

        form = QFormLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("الاسم الكامل (مطلوب)")
        self.phone_edit = QLineEdit()
        self.phone_edit.setPlaceholderText("رقم الهاتف (مثال: 0770123456)")
        self.email_edit = QLineEdit()
        self.email_edit.setPlaceholderText("الأيميل (اختياري)")
        self.machine_edit = QLineEdit(license_mod.machine_id())
        self.machine_edit.setReadOnly(True)
        self.machine_edit.setStyleSheet(
            "font-family:monospace;font-weight:bold;color:#3B82F6;"
        )
        form.addRow("الاسم الكامل:", self.name_edit)
        form.addRow("رقم الهاتف:", self.phone_edit)
        form.addRow("الأيميل:", self.email_edit)
        form.addRow("رقم الجهاز (تلقائي):", self.machine_edit)
        lay.addLayout(form)

        self.err = QLabel("")
        self.err.setStyleSheet("color:#DC4545;")
        lay.addWidget(self.err)

        row = QHBoxLayout()
        send_btn = QPushButton("إرسال الطلب")
        send_btn.setStyleSheet(
            "background:#16A36A;color:white;font-weight:bold;"
            "border:none;border-radius:6px;padding:9px 22px;"
        )
        send_btn.clicked.connect(self.send_request)
        cancel_btn = QPushButton("إلغاء")
        cancel_btn.clicked.connect(self.reject)
        row.addWidget(send_btn)
        row.addWidget(cancel_btn)
        lay.addLayout(row)

    def build_message(self):
        st = license_mod.activation_status()
        if st["activated"]:
            state = "مفعّل — تفعيل دائم"
        elif st["expired"]:
            state = "انتهت الفترة التجريبية — بانتظار كود التفعيل"
        else:
            state = (f"فترة تجريبية — {st['days_left']} من "
                     f"{license_mod.TRIAL_DAYS} أيام متبقية")
        return "\n".join([
            "طلب تفعيل برنامج ALASIL POS",
            f"الاسم الكامل: {self.name_edit.text().strip()}",
            f"رقم الهاتف: {self.phone_edit.text().strip()}",
            f"الأيميل: {self.email_edit.text().strip() or '—'}",
            f"رقم الجهاز: {self.machine_edit.text().strip()}",
            f"الحالة الحالية: {state}",
        ])

    def send_request(self):
        name = self.name_edit.text().strip()
        phone = self.phone_edit.text().strip()
        phone_digits = "".join(ch for ch in phone if ch.isdigit())
        if not name:
            self.err.setText("أدخل اسمك الكامل.")
            return
        if len(phone_digits) < 6:
            self.err.setText("أدخل رقم هاتف صحيحاً (6 أرقام على الأقل).")
            return
        msg = self.build_message()
        url = f"https://wa.me/{self.WHATSAPP_NUMBER}?text={quote(msg)}"
        QApplication.clipboard().setText(msg)  # نسخة احتياطية للصق يدوياً
        open_whatsapp(url)
        QMessageBox.information(
            self, "تم فتح واتساب",
            "تم فتح واتساب برسالة الطلب الجاهزة (وُنسخ النص أيضاً).\n"
            "اضغط إرسال داخل واتساب لإتمام الطلب."
        )
        self.accept()


class LoginWindow(QWidget):
    def __init__(self, on_ok):
        super().__init__()
        self.setObjectName("loginWnd")
        self.on_ok = on_ok
        self.setWindowTitle("ALASIL POS — تسجيل الدخول")
        self.resize(900, 600)
        pal = self.palette()
        pal.setColor(QPalette.Window, QColor("#142B4A"))
        self.setAutoFillBackground(True)
        self.setPalette(pal)
        root = QVBoxLayout(self)
        title = QLabel("ALASIL POS")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("color:#FFFFFF;font-size:36px;font-weight:900;")
        sub = QLabel("تسجيل دخول المدير أو الموظف")
        sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet("color:#DCE5F3;font-size:16px;")
        box = QWidget()
        box.setObjectName("loginBox")
        box.setMaximumWidth(420)
        f = QFormLayout(box)
        self.user_ed = QLineEdit()
        self.user_ed.setPlaceholderText("اسم المستخدم")
        self.pass_ed = QLineEdit()
        self.pass_ed.setPlaceholderText("كلمة السر")
        self.pass_ed.setEchoMode(QLineEdit.Password)
        for w in (self.user_ed, self.pass_ed):
            w.setMinimumHeight(44)
            w.setStyleSheet("background:#FFFFFF;color:#142B4A;border:1px solid #FFFFFF;border-radius:8px;padding:10px;font-size:16px;")
        f.addRow("المستخدم", self.user_ed)
        f.addRow("كلمة السر", self.pass_ed)
        self.err = QLabel("")
        self.err.setAlignment(Qt.AlignCenter)
        self.err.setStyleSheet("color:#DC4545;font-size:15px;")
        btn = QPushButton("دخول")
        btn.setMinimumHeight(48)
        btn.setStyleSheet("background:#16A36A;color:white;border:none;border-radius:8px;font-size:18px;font-weight:800;")
        btn.clicked.connect(self.try_login)
        self.pass_ed.returnPressed.connect(self.try_login)
        self.user_ed.returnPressed.connect(self.pass_ed.setFocus)
        roles = QHBoxLayout()
        ba = QPushButton("دخول كمدير")
        be = QPushButton("دخول كموظف")
        ba.setStyleSheet("background:#1769E8;color:white;padding:12px;border-radius:8px;font-weight:800;")
        be.setStyleSheet("background:#1257C4;color:white;padding:12px;border-radius:8px;font-weight:800;")
        ba.clicked.connect(lambda: (self.user_ed.setText("admin"), self.pass_ed.clear(), self.pass_ed.setFocus()))
        be.clicked.connect(lambda: (self.user_ed.setText("admin123"), self.pass_ed.clear(), self.pass_ed.setFocus()))
        roles.addWidget(ba)
        roles.addWidget(be)
        hint = QLabel("المدير: admin — كل الصفحات\nالموظف: admin123 — نقطة البيع والجملة والفواتير والعملاء\nأول تشغيل: غيّر كلمة السر الافتراضية فوراً")
        hint.setAlignment(Qt.AlignCenter)
        hint.setStyleSheet("color:#8FA3C2;font-size:14px;")
        root.addStretch()
        root.addWidget(title)
        root.addWidget(sub)
        hl = QHBoxLayout(); hl.addStretch(); hl.addWidget(box); hl.addStretch()
        root.addLayout(hl)
        root.addWidget(self.err)
        bh = QHBoxLayout(); bh.addStretch(); bh.addWidget(btn); bh.addStretch()
        root.addLayout(bh)
        rh = QHBoxLayout(); rh.addStretch(); rh.addLayout(roles); rh.addStretch()
        root.addLayout(rh)
        root.addWidget(hint)
        root.addStretch()

    def try_login(self):
        if db.failed_logins(15) >= 8:
            self.err.setText("الحساب مقفل مؤقتاً — انتظر 15 دقيقة")
            return
        u = self.user_ed.text().strip()
        pw = self.pass_ed.text()
        user = db.authenticate_user(u, pw)
        db.log_login(u, bool(user))
        if user:
            if user.get("must_change_pw"):
                if not self._force_new_password(user):
                    return
            self.on_ok(user)
        else:
            self.err.setText("اسم المستخدم أو كلمة السر غير صحيحة")

    def _force_new_password(self, user):
        dlg = QDialog(self)
        dlg.setWindowTitle("تغيير كلمة السر إلزامي")
        f = QFormLayout(dlg)
        lab = QLabel("لأمان الحساب يجب تعيين كلمة سر جديدة (8 أحرف على الأقل).")
        lab.setWordWrap(True)
        f.addRow(lab)
        a = QLineEdit(); a.setEchoMode(QLineEdit.Password)
        b = QLineEdit(); b.setEchoMode(QLineEdit.Password)
        f.addRow("كلمة السر الجديدة", a)
        f.addRow("تأكيد", b)
        err = QLabel(""); err.setStyleSheet("color:#DC4545;")
        f.addRow(err)
        ok = QPushButton("حفظ ودخول")
        def go():
            p1, p2 = a.text(), b.text()
            if len(p1) < 8:
                err.setText("8 أحرف على الأقل")
                return
            if p1 != p2:
                err.setText("التأكيد غير مطابق")
                return
            if p1 in ("admin", "emp123", "1234", "0000"):
                err.setText("لا تستخدم كلمة سر افتراضية")
                return
            with db.user_context(user):
                db.set_user_password(user["id"], p1, must_change=False)
            user["must_change_pw"] = 0
            dlg.accept()
        ok.clicked.connect(go)
        f.addRow(ok)
        return dlg.exec() == QDialog.Accepted


class LockScreen(QDialog):
    """شاشة قفل البرنامج — خلفية الصورة الرسمية + فتح بـPIN أو كلمة السر.

    لا تُغلق الجلسة تلقائياً: الزر «إغلاق البرنامج» يحافظ على السلوك القديم.
    """

    def __init__(self, user=None, parent=None):
        super().__init__(parent)
        self.user = user or {}
        self.setWindowTitle("ALASIL POS — قفل الشاشة")
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.Dialog)
        self.setMinimumSize(960, 600)
        self._bg = QPixmap(
            str(Path(__file__).resolve().parent / "assets" / "lock_bg.png"))
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 24, 24, 24)
        root.addStretch()
        panel = QWidget()
        panel.setMaximumWidth(500)
        panel.setStyleSheet(
            "background:rgba(8,12,20,0.84);"
            "border:1px solid rgba(23,105,232,0.45);"
            "border-radius:18px;padding:28px;")
        v = QVBoxLayout(panel)
        v.setSpacing(12)
        ic = QLabel("🔒")
        ic.setAlignment(Qt.AlignCenter)
        ic.setStyleSheet("font-size:44px;background:transparent;border:none;")
        v.addWidget(ic)
        t = QLabel("الشاشة مقفلة")
        t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet(
            "color:#FFFFFF;font-size:26px;font-weight:900;"
            "background:transparent;border:none;")
        v.addWidget(t)
        s = QLabel("أدخل رمزك (PIN أو كلمة سر الموظف) لفتح القفل")
        s.setAlignment(Qt.AlignCenter)
        s.setStyleSheet(
            "color:#E3EAF4;font-size:14px;background:transparent;border:none;")
        v.addWidget(s)
        self.pin = QLineEdit()
        self.pin.setEchoMode(QLineEdit.Password)
        self.pin.setPlaceholderText("••••••")
        self.pin.setAlignment(Qt.AlignCenter)
        self.pin.setStyleSheet(
            "QLineEdit{background:#0E1729;"
            "border:1px solid rgba(23,105,232,0.55);border-radius:10px;"
            "color:#FFFFFF;font-size:22px;letter-spacing:6px;padding:12px;"
            "selection-background-color:#D08A22;}")
        self.pin.setMinimumHeight(48)
        self.pin.returnPressed.connect(self.try_unlock)
        v.addWidget(self.pin)
        self.status = QLabel("")
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setStyleSheet(
            "color:#EF6B6B;font-size:13px;background:transparent;border:none;")
        self.status.setMinimumHeight(18)
        v.addWidget(self.status)
        row = QHBoxLayout()
        self.ok_btn = QPushButton("🔓  فتح القفل")
        self.ok_btn.setStyleSheet(
            "QPushButton{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            "stop:0 #3B82F6,stop:1 #1769E8);color:#ffffff;border:none;"
            "border-radius:10px;padding:12px 26px;font-size:16px;font-weight:900;}"
            "QPushButton:hover{background:#3B82F6;}")
        self.ok_btn.clicked.connect(self.try_unlock)
        self.close_btn = QPushButton("إغلاق البرنامج")
        self.close_btn.setStyleSheet(
            "QPushButton{background:transparent;color:#DCE5F3;"
            "border:1px solid #8FA3C2;border-radius:10px;"
            "padding:12px 20px;font-size:14px;}"
            "QPushButton:hover{background:rgba(255,255,255,0.10);}")
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.ok_btn)
        row.addWidget(self.close_btn)
        v.addLayout(row)
        hint = QLabel(
            "لا يوجد رمز بعد؟ اطلب من المدير ضبطه، أو أغلق البرنامج "
            "وأعد الدخول بكلمة السر.")
        hint.setWordWrap(True)
        hint.setAlignment(Qt.AlignCenter)
        hint.setStyleSheet(
            "color:#8FA3C2;font-size:12px;background:transparent;border:none;")
        v.addWidget(hint)
        root.addWidget(panel, 0, Qt.AlignCenter)
        root.addStretch()
        self.pin.setFocus()

    def paintEvent(self, ev):
        p = QPainter(self)
        try:
            if self._bg.isNull():
                p.fillRect(self.rect(), QColor("#142B4A"))
            else:
                cov = self._bg.scaled(
                    self.size(), Qt.KeepAspectRatioByExpanding,
                    Qt.SmoothTransformation)
                p.drawPixmap((self.width() - cov.width()) // 2,
                             (self.height() - cov.height()) // 2, cov)
                # تعتيم خفيف خلف اللوحة لوضوح النص
                p.fillRect(self.rect(), QColor(0, 0, 0, 70))
        finally:
            p.end()

    def try_unlock(self):
        code = self.pin.text().strip()
        if not code:
            self.status.setText("أدخل الرمز أولاً")
            return
        ok = False
        try:
            puser = db.authenticate_pin(code)
            if puser:
                # هوية الجلسة لا تُسرَب: PIN يخص مستخدماً آخر = لا يفتح
                # (يجب إغلاق البرنامج وإعادة الدخول بالحساب الصحيح) §9.4
                same = (str(puser.get("id")) == str(self.user.get("id"))
                        or puser.get("username") == self.user.get("username"))
                ok = bool(same)
                if not same:
                    self.status.setText(
                        "الرمز يخص مستخدماً آخر — أعد الدخول بالحساب الصحيح")
                    self.pin.clear()
                    self.pin.setFocus()
                    return
            elif self.user.get("username") and db.authenticate_user(
                    self.user["username"], code):
                ok = True
        except Exception:
            ok = False
        if ok:
            self.accept()
            return
        self.status.setText("رمز غير صحيح — حاول مجدداً")
        self.pin.clear()
        self.pin.setFocus()


class MainWindow(QMainWindow):
    def __init__(self, user):
        super().__init__()
        self.lang = "ar"
        self.user = db.apply_role_permissions(user)
        # سياق الجلسة لبوابة الصلاحيات في طبقة العمليات (§9)
        db.set_current_user(self.user)
        self.last_invoice = None
        self.current_customer = None
        self.cart = []  # {id,name,price,qty,emoji}
        self.discount = 0.0
        self.cat_id = 1
        self.setWindowTitle("ALASIL POS 1.0")
        scr = QApplication.primaryScreen()
        geo = scr.availableGeometry() if scr else None
        self.setMinimumSize(640, 480)
        if geo:
            self.resize(max(800, geo.width()), max(560, geo.height()))
        else:
            self.resize(1280, 720)

        self.apply_theme()

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        self.root_lay = QVBoxLayout(root)
        self.root_lay.setContentsMargins(0, 0, 0, 0)
        self.root_lay.setSpacing(0)

        self.top = QWidget()
        self.top.setObjectName("topBar")
        self.top.setMinimumHeight(56)
        self.top.setMaximumHeight(96)
        self.root_lay.addWidget(self.top)

        self.body = QWidget()
        self.root_lay.addWidget(self.body, 1)

        self.statusBar().showMessage("ALASIL POS")
        self.build_top()
        self.build_body()
        self.build_trial_bar()
        self.apply_theme()
        self.apply_dir()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(1000)
        self.tick()
        self.refresh_products()
        self.refresh_cart()
        self.refresh_stats()
        QShortcut(QKeySequence("F2"), self, activated=self.ask_discount)
        QShortcut(QKeySequence("F3"), self, activated=self.focus_pos_search)
        QShortcut(QKeySequence("F4"), self, activated=self.edit_selected_qty)
        QShortcut(QKeySequence("F8"), self, activated=self.clear_cart)
        QShortcut(QKeySequence("F9"), self, activated=self.do_hold)
        QShortcut(QKeySequence("F10"), self, activated=self.do_pay)
        QShortcut(QKeySequence("F12"), self, activated=lambda: self.do_pay_method("cash"))
        QShortcut(QKeySequence("Delete"), self, activated=self.delete_selected_cart)
        self._calc = None
        self.goto_page(self.first_allowed_page())
        self.scan_url = ""
        try:
            self.scan_url = scanner_server.start()
        except scanner_server.ScannerStartError as exc:
            message = str(exc)  # explicitly safe, no underlying exception text
            self.statusBar().showMessage(message, 15000)
            QTimer.singleShot(0, lambda: QMessageBox.warning(self, "الماسح غير متاح", message))
        self._apply_network()
        self.scan_timer = QTimer(self)
        self.scan_timer.timeout.connect(self.poll_phone_scans)
        self.scan_timer.start(200)

    def apply_theme(self, size=None):
        try:
            size = int(size if size is not None else db.get_setting("font_size", "18") or 18)
        except ValueError:
            size = 18
        if size < 16:
            size = 18
        size = max(16, min(26, size))
        UI["font"] = size
        self.font_size = size
        sm, md, lg = size, size + 3, size + 7
        xl, xxl = size + 12, size + 18
        xs, xxxl = max(10, size - 6), size + 30
        theme = "dark" if db.get_setting("theme", "light") == "dark" else "light"
        tpl = (ROOT / ("styles_dark.qss" if theme == "dark" else "styles.qss")).read_text(encoding="utf-8")
        # مستوى التطبيق — كي تُطبَّق الهوية على كل الشاشات المستقلة
        # (الدخول، القفل، التفعيل، MessageBox) لا على النافذة الرئيسية فقط
        QApplication.instance().setStyleSheet(
            tpl.format(base=size, sm=sm, md=md, lg=lg, xl=xl, xxl=xxl, xs=xs, xxxl=xxxl))
        QApplication.instance().setFont(QFont("Noto Naskh Arabic UI", size))
        if hasattr(self, "top"):
            h = max(48, min(76, 38 + size))
            self.top.setMinimumHeight(h)
            self.top.setMaximumHeight(h)
        for tbl in self.findChildren(QTableWidget):
            tbl.verticalHeader().setDefaultSectionSize(max(32, size + 14))
            f = tbl.font()
            f.setPointSize(size)
            tbl.setFont(f)
        if hasattr(self, "font_preview"):
            self.font_preview.setText(f"معاينة: حجم الخط {size} — ALASIL POS  مرحباً")
        if hasattr(self, "grid") and hasattr(self, "search"):
            self.refresh_products()
        if hasattr(self, "_fit_top"):
            self._fit_top()

    def can(self, key):
        if key == "dashboard":
            # لوحة التحكم عرض فقط ومفتوحة للجميع — بلا تغيير نظام الصلاحيات
            return True
        return db.user_can(self.user, key)

    _NAV_ICONS = {"dashboard": "\U0001f3e0", "pos": "\U0001f6d2", "wholesale": "\U0001f4e6",
                  "products": "\U0001f3f7\ufe0f", "cats": "\U0001f5c2\ufe0f",
                  "sales": "\U0001f9fe", "reports": "\U0001f4ca",
                  "customers": "\U0001f465", "specs": "\U0001f3a8",
                  "admin": "\U0001f6e0\ufe0f", "settings": "\u2699\ufe0f", "reminders": "\U0001f7e2"}

    def _nav_icon(self, key):
        return self._NAV_ICONS.get(key, "•")

    def rebuild_sidebar(self):
        """تحديث نصوص الشريط الجانبي عند تغيير اللغة."""
        for b, key, _page in getattr(self, "_nav_btns", []):
            b.setText(self._nav_icon(key) + "  " + self.nav_label(key))
        for sec, gname in getattr(self, "_side_sections", []):
            sec.setText(self._section_text(gname))

    def _section_text(self, ar_name):
        if self.lang == "ar":
            return ar_name
        return {"البيع": "VENTE", "المخزون": "STOCK", "الرئيسية": "ACCUEIL",
                "الإدارة": "GESTION", "النظام": "SYSTÈME"}.get(ar_name, ar_name)

    def toggle_sidebar(self):
        if hasattr(self, "side_bar"):
            self.side_bar.setVisible(not self.side_bar.isVisible())

    def toggle_theme(self):
        cur = db.get_setting("theme", "light")
        db.set_setting("theme", "dark" if cur == "light" else "light")
        self.apply_theme()
        self._sync_theme_btn()

    def _sync_theme_btn(self):
        if not hasattr(self, "theme_btn"):
            return
        dark = db.get_setting("theme", "light") == "dark"
        self.theme_btn.setText("☀  نهاري" if dark else "🌙  ليلي")

    def build_trial_bar(self):
        """شريط سفلي: تنبيه النسخة التجريبية + الاتصال بالبائع + تفعيل."""
        self.trial_bar = QFrame()
        self.trial_bar.setObjectName("trialBar")
        lay = QHBoxLayout(self.trial_bar)
        lay.setContentsMargins(14, 5, 14, 5)
        lay.setSpacing(10)
        ic = QLabel("⏳")
        ic.setStyleSheet("font-size:15px;")
        msg = QLabel(f"هذه النسخة تجريبية لمدة {license_mod.TRIAL_DAYS} يوماً "
                     "— يرجاء تفعيل البرنامج")
        msg.setObjectName("trialMsg")
        lay.addWidget(ic)
        lay.addWidget(msg)
        lay.addStretch()
        contact = QPushButton("الاتصال بنا")
        contact.setObjectName("trialContact")
        contact.setCursor(Qt.PointingHandCursor)
        contact.setToolTip("فتح نموذج الطلب — رسالة واتساب جاهزة للبائع")
        contact.clicked.connect(lambda: ActivationRequestDialog(self).exec())
        lay.addWidget(contact)
        act = QPushButton("تفعيل الآن")
        act.setObjectName("trialActivate")
        act.setCursor(Qt.PointingHandCursor)
        act.clicked.connect(self._trial_activate_clicked)
        self._trial_activate_btn = act
        lay.addWidget(act)
        self.root_lay.addWidget(self.trial_bar)   # أسفل الجسم، فوق شريط الحالة
        self.refresh_trial_bar()

    def _trial_activate_clicked(self):
        if self.can("license"):
            self.goto_page(12)
        else:
            QMessageBox.information(self, "ALASIL",
                                    "التفعيل متاح للمسؤول فقط — تواصل مع الإدارة.")

    def refresh_trial_bar(self):
        """إظهار/إخفاء شريط التجربة حسب حالة التفعيل."""
        if not hasattr(self, "trial_bar"):
            return
        try:
            activated = license_mod.is_activated()
        except Exception:
            activated = False
        self.trial_bar.setVisible(not activated)
        if hasattr(self, "_trial_activate_btn"):
            self._trial_activate_btn.setVisible(self.can("license"))

    def _update_lic_chip(self):
        if not hasattr(self, "lic_chip"):
            return
        try:
            st = license_mod.activation_status()
        except Exception:
            return
        if st.get("activated"):
            self.lic_chip.setText("✓  مفعّل")
            state = "active"
        elif st.get("trial"):
            self.lic_chip.setText(f"🧪  تجربة: {st.get('days_left', 0)} يوم")
            state = "trial"
        else:
            self.lic_chip.setText("⚠  منتهي")
            state = "expired"
        self.lic_chip.setProperty("state", state)
        self.lic_chip.style().unpolish(self.lic_chip)
        self.lic_chip.style().polish(self.lic_chip)
        self.refresh_trial_bar()

    def _bell_clicked(self):
        if self.can("reminders"):
            self.goto_page(10)
        else:
            QMessageBox.information(self, "ALASIL", "لا تملك صلاحية فتح التذكيرات.")

    def rebuild_nav_menu(self):
        if not hasattr(self, "nav_menu"):
            return
        self.nav_menu.clear()
        self._nav_actions = []
        for key, page in self._nav_map:
            if not self.can(key):
                continue
            act = self.nav_menu.addAction(self.nav_label(key))
            act.setData(page)
            act.triggered.connect(lambda checked=False, p=page: self.goto_page(p))
            self._nav_actions.append((act, key, page))

    def nav_label(self, key, other=False):
        ar = {
            "dashboard": "لوحة التحكم",
            "pos": "نقطة البيع", "wholesale": "الجملة", "products": "المنتجات",
            "cats": "التصنيفات", "sales": "الفواتير", "reports": "التقارير",
            "customers": "عملاء يَدين", "specs": "اختصاصات", "admin": "الإدارة",
            "settings": "الإعدادات", "reminders": "تذكيرات الديون",
        }
        fr = {
            "dashboard": "Tableau de bord",
            "pos": "Caisse", "wholesale": "Gros", "products": "Produits",
            "cats": "Catégories", "sales": "Factures", "reports": "Rapports",
            "customers": "Crédit", "specs": "Métiers", "admin": "Admin",
            "settings": "Paramètres", "reminders": "Rappels dettes",
        }
        lang = ("fr" if self.lang == "ar" else "ar") if other else self.lang
        return (ar if lang == "ar" else fr).get(key, key)

    def t(self, k):
        return TEXTS[self.lang][k]

    def apply_dir(self):
        d = Qt.RightToLeft if self.lang == "ar" else Qt.LeftToRight
        self.setLayoutDirection(d)
        QApplication.instance().setLayoutDirection(d)

    def build_top(self):
        lay = QHBoxLayout(self.top)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(4)
        # ☰ يُظهر/يخفي الشريط الجانبي (كما في صورة المرجع)
        ham = QPushButton("☰")
        ham.setObjectName("hamburgerBtn")
        ham.setCursor(Qt.PointingHandCursor)
        ham.clicked.connect(self.toggle_sidebar)
        lay.addWidget(ham)

        self._nav_map = [
            ("dashboard", 11),
            ("pos", 0), ("wholesale", 9), ("products", 1), ("cats", 2),
            ("sales", 3), ("reports", 4), ("customers", 5), ("specs", 6), ("admin", 7), ("settings", 8),
            ("reminders", 10),
        ]
        self.menu_btn = QToolButton()
        self.menu_btn.setText("☰  القائمة")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.nav_menu = QMenu(self)
        self._nav_actions = []
        self.menu_btn.setMenu(self.nav_menu)
        self.rebuild_nav_menu()
        self.menu_btn.hide()
        # شعار الرأس + رقم الإصدار (§6)
        wm = QLabel("ALASIL POS")
        wm.setObjectName("headWordmark")
        lay.addWidget(wm)
        ver = QLabel("v1.0")
        ver.setObjectName("headVersion")
        lay.addWidget(ver)
        sep1 = QFrame()
        sep1.setObjectName("headSep")
        sep1.setFrameShape(QFrame.VLine)
        lay.addWidget(sep1)
        # اسم الصفحة بالعربية + الترجمة الفرنسية أسفل العنوان (§6)
        title_col = QVBoxLayout()
        title_col.setSpacing(0)
        title_col.setContentsMargins(0, 0, 0, 0)
        self.page_chip = QLabel("نقطة البيع")
        self.page_chip.setObjectName("pageChip")
        self.page_sub = QLabel("Caisse")
        self.page_sub.setObjectName("pageSub")
        title_col.addWidget(self.page_chip)
        title_col.addWidget(self.page_sub)
        lay.addLayout(title_col)

        lay.addStretch()

        # التاريخ والوقت (§6)
        self.clock = QLabel("")
        self.clock.setObjectName("clock")
        lay.addWidget(self.clock)

        self.lic_chip = QLabel("")
        self.lic_chip.setObjectName("licChip")
        self._update_lic_chip()
        lay.addWidget(self.lic_chip)

        self.net_chip = QLabel("●  وضع مستقل")
        self.net_chip.setObjectName("netChip")
        lay.addWidget(self.net_chip)

        role_ar = "مدير" if self.user.get("role") == "admin" else "موظف"
        user = QLabel("👤  " + self.user["display_name"] + "\n● متصل  (" + role_ar + ")")
        user.setObjectName("userChip")
        user.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(user)
        self.user_lbl = user

        # قائمة المستخدم: إعدادات + ثيم + خروج (وظائف موجودة — بلا منطق جديد)
        user_menu_btn = QToolButton()
        user_menu_btn.setText("▾")
        user_menu_btn.setObjectName("userMenuBtn")
        user_menu_btn.setPopupMode(QToolButton.InstantPopup)
        user_menu_btn.setCursor(Qt.PointingHandCursor)
        user_menu_btn.setToolTip(self.user.get("display_name") or "")
        um = QMenu(self)
        act_set = um.addAction("⚙  الإعدادات" if self.lang == "ar" else "⚙  Paramètres")
        act_set.triggered.connect(lambda: self.goto_page(8))
        act_theme = um.addAction("🌙  تبديل المظهر" if self.lang == "ar" else "🌙  Thème")
        act_theme.triggered.connect(self.toggle_theme)
        um.addSeparator()
        act_quit = um.addAction("🚪  خروج" if self.lang == "ar" else "🚪  Quitter")
        act_quit.triggered.connect(self.close)
        user_menu_btn.setMenu(um)
        lay.addWidget(user_menu_btn)

        bell = QPushButton("🔔")
        bell.setObjectName("bellBtn")
        bell.setCursor(Qt.PointingHandCursor)
        bell.setToolTip("تذكيرات الديون")
        bell.clicked.connect(self._bell_clicked)
        lay.addWidget(bell)

        quit_btn = QPushButton("خروج")
        self.quit_btn = quit_btn
        quit_btn.setObjectName("quitBtn")
        quit_btn.setCursor(Qt.PointingHandCursor)
        quit_btn.clicked.connect(self.close)
        lay.addWidget(quit_btn)

        # (التاريخ والوقت يُعرضان في الشريط العلوي — انظر أعلاه؛ self.clock مخزّن أعلاه)

        calc_btn = QPushButton("🖩  حاسبة")
        calc_btn.setObjectName("langBtn")
        calc_btn.setCursor(Qt.PointingHandCursor)
        calc_btn.clicked.connect(self.open_calculator)
        lay.addWidget(calc_btn)
        self.calc_btn = calc_btn

    def build_body(self):
        wrap = QHBoxLayout(self.body)
        wrap.setContentsMargins(0, 0, 0, 0)
        wrap.setSpacing(0)
        self.body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # شريط تنقل جانبي مجموعات كما في صورة المرجع — ظاهر في كل الصفحات
        # القائمة داخل منطقة تمرير حتى لا تتداخل العناصر عند النوافذ الصغيرة
        self.side_bar = QWidget()
        self.side_bar.setObjectName("sideBar")
        side_lay = QVBoxLayout(self.side_bar)
        side_lay.setContentsMargins(6, 6, 6, 8)
        side_lay.setSpacing(4)

        # الشريط العلوي الأيمن للشريط الجانبي: شعار ذهبي + الاسم + الوسم
        logo_row = QHBoxLayout()
        logo_row.setSpacing(6)
        logo_a = QLabel("A")
        logo_a.setObjectName("logoA")
        logo_col = QVBoxLayout()
        logo_col.setSpacing(0)
        logo = QLabel("ALASIL POS")
        logo.setObjectName("logo")
        tag = QLabel("Smart Business Solution")
        tag.setObjectName("logoSub")
        logo_col.addWidget(logo)
        logo_col.addWidget(tag)
        logo_row.addWidget(logo_a)
        logo_row.addLayout(logo_col)
        logo_row.addStretch()
        side_lay.addLayout(logo_row)
        self.logo_sub = tag

        nav_scroll = QScrollArea()
        nav_scroll.setObjectName("navScroll")
        nav_scroll.setWidgetResizable(True)
        nav_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        nav_scroll.setFrameShape(QFrame.NoFrame)
        nav_host = QWidget()
        nav_host.setObjectName("navHost")
        nav_lay = QVBoxLayout(nav_host)
        nav_lay.setContentsMargins(0, 0, 0, 0)
        nav_lay.setSpacing(2)
        # مجموعات القوائم كما في الصورة: البيع / المخزون / الإدارة / النظام
        self._side_sections = []
        groups = [
            ("الرئيسية", ["dashboard"]),
            ("البيع", ["pos", "sales", "wholesale"]),
            ("المخزون", ["products", "cats"]),
            ("الإدارة", ["customers", "reminders", "reports", "specs"]),
            ("النظام", ["admin", "settings"]),
        ]
        self._nav_btns = []
        for gname, keys in groups:
            members = [(k, p) for k, p in self._nav_map if k in keys and self.can(k)]
            if not members:
                continue
            sec = QLabel(self._section_text(gname))
            sec.setObjectName("sideSection")
            nav_lay.addWidget(sec)
            self._side_sections.append((sec, gname))
            for key, page in members:
                b = QPushButton(self._nav_icon(key) + "  " + self.nav_label(key))
                b.setObjectName("navBtn")
                b.setCheckable(True)
                b.setCursor(Qt.PointingHandCursor)
                b.clicked.connect(lambda _, p=page: self.goto_page(p))
                nav_lay.addWidget(b)
                self._nav_btns.append((b, key, page))
        nav_lay.addStretch()
        nav_scroll.setWidget(nav_host)
        side_lay.addWidget(nav_scroll, 1)

        # أسفل الشريط: مبدّل الليل/النهار + اللغة (كما في الصورة)
        self.theme_btn = QPushButton("🌙  ليلي")
        self.theme_btn.setObjectName("sideFootBtn")
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.clicked.connect(self.toggle_theme)
        side_lay.addWidget(self.theme_btn)
        self._sync_theme_btn()

        foot = QHBoxLayout()
        foot.setSpacing(6)
        self.btn_ar = QPushButton("🌐  العربية")
        self.btn_fr = QPushButton("Français")
        for b, lg in ((self.btn_ar, "ar"), (self.btn_fr, "fr")):
            b.setObjectName("sideFootBtn")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _, x=lg: self.set_lang(x))
            foot.addWidget(b, 1)
        self.btn_ar.setProperty("active", "true")
        side_lay.addLayout(foot)

        self.side_bar.setFixedWidth(236)
        wrap.addWidget(self.side_bar)

        self.pages = QStackedWidget()
        self.pages.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        wrap.addWidget(self.pages, 1)

        self.pos_page = QWidget()
        self.pages.addWidget(self.pos_page)
        self.build_pos(self.pos_page)
        self.pages.addWidget(self.build_products_page())
        self.pages.addWidget(self.build_cats_page())
        self.pages.addWidget(self.build_sales_page())
        self.pages.addWidget(self.build_reports_page())
        self.pages.addWidget(self.build_customers_page())
        self.pages.addWidget(self.build_specs_page())
        self.admin_hub = AdminHub(self)
        self.pages.addWidget(self.admin_hub)
        self.pages.addWidget(self.build_settings_page())
        self.ws_page = WholesalePage(self)
        self.pages.addWidget(self.ws_page)
        self.pages.addWidget(self.build_reminders_page())
        # لوحة التحكم (index11 — تُضاف آخراً كي لا تنزّح فهارس الصفحات)
        self.pages.addWidget(self.build_dashboard_page())
        self.pages.currentChanged.connect(self.on_page)

        self.cart_panel = QWidget()
        self.cart_panel.setObjectName("cartPanel")
        self.cart_panel.hide()
        self.build_cart()
        # الحالة الأولى: نقطة البيع مختارة → الشريط الجانبي مخفي (سلوك Aronium)
        self.on_page(self.pages.currentIndex())
        # جداول كل الصفحات = مظهر ERP موحّد (باستثناء جدول تذكرة POS المحمي)
        for _t in self.findChildren(QTableWidget):
            if _t.objectName() != "posTicket":
                _t.setObjectName("erpTable")
                _t.setAlternatingRowColors(True)
                _t.setStyleSheet("")  # التنسيقات القديمة المضمنة تتفوّق على القوالب — نزيلها
        # تنبيهات المخزون/الصلاحية عند الفتح — نافذة صغيرة غير حاجبة
        QTimer.singleShot(700, self._startup_alerts)
        # فحص الديون المستحقة لتذكيرات واتساب (مرة واحدة يومياً — بلا تكرار)
        QTimer.singleShot(1100, self._check_debt_reminders)
        # استرداد عمليات TPE غير المنتهية بعد الانهيار (إعلان فقط — بلا إعادة)
        QTimer.singleShot(1400, self._tpe_recovery_check)

    def _aronium_btn(self, title, key="", accent="#1769E8", bar="#1769E8", icon=""):
        b = QPushButton()
        b.setCursor(Qt.PointingHandCursor)
        b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        b.setMinimumSize(58, 48)
        lines = []
        if key:
            lines.append(key)
        if icon:
            lines.append(icon)
        lines.append(title)
        b.setText("\n".join(lines))
        # بطاقة بيضاء (أخضر للدفع، أحمر للإلغاء) — كما في صورة المرجع
        if accent == "#16A36A":  # دفع
            bg, bd, fg, hov = "#16A36A", "#12855A", "#ffffff", "#16A36A"
        elif accent == "#DC4545":  # إلغاء
            bg, bd, fg, hov = "#DC4545", "#C23636", "#ffffff", "#EF6B6B"
        else:
            bg, bd, fg, hov = "#ffffff", "#E3EAF4", "#142B4A", "#E9F1FE"
        b.setStyleSheet(
            f"QPushButton{{background:{bg};color:{fg};border:1px solid {bd};"
            f"border-radius:9px;padding:5px 3px;"
            f"font-size:13px;font-weight:800;}}"
            f"QPushButton:hover{{background:{hov};}}"
            f"QPushButton:pressed{{background:{hov};}}"
        )
        return b

    def build_dashboard_page(self):
        """لوحة التحكم — الواجهة الرئيسية (§3 من مواصفة الهوية)."""
        from dashboard_page import DashboardPage
        self.dash = DashboardPage(self)
        return self.dash

    def build_pos(self, page):
        page.setObjectName("posAronium")
        page.setLayoutDirection(Qt.LeftToRight)
        page.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        root = QHBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 8, 12, 8)
        ll.setSpacing(7)

        # عنوان الصفحة كما في الصورة
        self.pos_title = QLabel("نقطة البيع")
        self.pos_title.setObjectName("posTitle")
        ll.addWidget(self.pos_title)

        # شريط الإجمالي الداكن: ملخص السطر + الإجمالي ذهبي + المبلغ الكبير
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
        self.v_tot = QLabel(money(0, self.lang))
        self.v_tot.setObjectName("totalBig")
        self.v_tot.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.v_tot.setMinimumHeight(44)
        tbar_lay.addWidget(self.v_tot)
        ll.addWidget(total_bar)

        # (أُزيل شريط المجموع الفرعي/الخصم/الضريبة من الشاشة بطلب المستخدم)
        bar = QHBoxLayout()
        scan = QPushButton("▮▮▮")
        scan.setObjectName("scanBtn")
        scan.setFixedWidth(52)
        scan.clicked.connect(self.open_phone_scanner)
        bar.addWidget(scan)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("بحث عن منتج بالاسم أو الباركود  (F3)")
        self.search.textChanged.connect(self.refresh_products)
        self.search.returnPressed.connect(self.try_barcode)
        bar.addWidget(self.search, 1)
        self.count_chip = QLabel("0 سطر · 0 منتج")
        self.count_chip.setObjectName("countChip")
        bar.addWidget(self.count_chip)
        ll.addLayout(bar)

        self.cart_title = QLabel("")
        self.cart_title.hide()
        self.cust = QPushButton("👤  عميل")
        self.cust.setCursor(Qt.PointingHandCursor)
        self.cust.setStyleSheet("color:#1769E8;background:transparent;border:none;text-align:left;font-weight:800;")
        self.cust.clicked.connect(self.pick_customer)
        ll.addWidget(self.cust)

        self.cart_table = QTableWidget(0, 5)
        self.cart_table.setObjectName("posTicket")
        self.cart_table.setHorizontalHeaderLabels(
            ["اسم المنتج", "الكمية", "السعر", "المبلغ", "حذف"])
        self.cart_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.cart_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.cart_table.verticalHeader().setVisible(False)
        self.cart_table.setShowGrid(False)
        self.cart_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.cart_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.empty_lbl = QLabel("لا توجد عناصر\nأضف منتجات بالباركود أو اضغط F3 للبحث")
        self.empty_lbl.setObjectName("emptyPos")
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        self.ticket_stack = QStackedWidget()
        self.ticket_stack.addWidget(self.empty_lbl)
        self.ticket_stack.addWidget(self.cart_table)
        ll.addWidget(self.ticket_stack, 1)

        # hidden catalog used by F3
        self.cat_row = QHBoxLayout()
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setSpacing(8)
        self.prod_scroll = QScrollArea()
        self.prod_scroll.setWidgetResizable(True)
        self.prod_scroll.setWidget(self.grid_host)
        # (أُزيلت بطاقات الإحصائيات — مبيعات اليوم/عدد الفواتير/المباعة/
        #  الأرباح اليومية — من شاشة نقطة البيع بطلب المستخدم؛ تبقى في التقارير)
        self.print_btn = QPushButton("طباعة")
        self.ret_btn = QPushButton("إرجاع")
        self.print_btn.hide(); self.ret_btn.hide()

        root.addWidget(left, 1)

        right = QWidget()
        right.setObjectName("posKeys")
        right.setMinimumWidth(200)
        right.setStyleSheet("background:transparent;")
        rg = QGridLayout(right)
        rg.setContentsMargins(14, 10, 14, 10)
        rg.setSpacing(8)

        def tile(r, c, title, key, fn, icon="", bar="#1769E8", accent="#1769E8", rs=1, cs=1):
            b = self._aronium_btn(title, key, accent, bar, icon)
            b.clicked.connect(fn)
            rg.addWidget(b, r, c, rs, cs)
            return b

        tile(0, 0, "حذف", "Del", self.delete_selected_cart, "✕", "#718096")
        tile(0, 1, "بحث", "F3", self.focus_pos_search, "🔍", "#1769E8")
        tile(0, 2, "الكمية", "F4", self.edit_selected_qty, "🔢", "#1769E8")
        tile(0, 3, "بيع جديد", "F8", self.clear_cart, "＋", "#1769E8")
        tile(1, 0, "نقداً", "F12", lambda: self.do_pay_method("cash"), "💵", "#16A36A")
        tile(1, 1, "بطاقة", "", lambda: self.do_pay_method("card"), "💳", "#3b82f6")
        tile(1, 2, "خصم بطاقة", "", lambda: self.do_pay_method("card"), "🏧", "#3b82f6")
        tile(2, 0, "شيك", "", lambda: self.do_pay_method("mixed"), "📄", "#1769E8")
        tile(2, 1, "قسيمة", "", lambda: self.do_pay_method("mixed"), "🎟", "#1769E8")
        tile(2, 2, "آجل", "", lambda: self.do_pay_method("credit"), "🧾", "#E9A23B")
        tile(3, 0, "خصم", "F2", self.ask_discount, "%", "#E9A23B", "#1769E8", 1, 2)
        tile(3, 2, "درج النقود", "", lambda: QMessageBox.information(self, "ALASIL", "تم إرسال أمر فتح درج النقود"), "🖨", "#1769E8", "#1769E8", 1, 2)
        self.hold_btn = tile(4, 0, "حفظ", "F9", self.do_hold, "💾", "#1769E8")
        self.ret_btn = tile(4, 1, "إرجاع", "", self.do_return, "↩", "#E9A23B")
        self.pay_btn = tile(4, 2, "دفع", "F10", self.do_pay, "✓", "#ffffff", "#16A36A", 1, 2)
        tile(5, 0, "قفل", "", self.lock_pos, "🔒", "#1769E8")
        tile(5, 1, "تعليق", "F7", self.do_hold, "⏸", "#1769E8")
        self.clr_btn = tile(5, 2, "إلغاء", "", self.clear_cart, "🗑", "#ffffff", "#DC4545")
        tile(5, 3, "المزيد", "", self.open_pos_more, "⋯", "#1769E8")
        keys_scroll = QScrollArea()
        keys_scroll.setWidgetResizable(True)
        keys_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        keys_scroll.setFrameShape(QFrame.NoFrame)
        keys_scroll.setWidget(right)
        self.pos_split = QSplitter(Qt.Horizontal)
        self.pos_split.addWidget(left)
        self.pos_split.addWidget(keys_scroll)
        self.pos_split.setStretchFactor(0, 3)
        self.pos_split.setStretchFactor(1, 2)
        self.pos_split.setSizes([900, 420])
        root.addWidget(self.pos_split, 1)
        self.update_cust_label()
        self.rebuild_cats()
        try:
            self.refresh_stats()
        except Exception:
            pass

    def _stat_card(self, label, value, role=""):
        f = QFrame()
        f.setObjectName("statCard")
        if role:
            f.setProperty("role", role)
        l = QVBoxLayout(f)
        l.setContentsMargins(10, 6, 10, 6)
        l.setSpacing(2)
        v = QLabel(value)
        v.setObjectName("statVal")
        if role:
            v.setProperty("role", role)
        lb = QLabel(label)
        lb.setObjectName("statLbl")
        l.addWidget(v)
        l.addWidget(lb)
        f._val, f._lbl = v, lb
        return f

    def rebuild_cats(self):
        while self.cat_row.count():
            w = self.cat_row.takeAt(0).widget()
            if w:
                w.deleteLater()
        icons = {1: "⊞", 2: "🧺", 3: "🥤", 4: "🧴", 5: "👕", 6: "🖥"}
        for c in db.fetch_categories():
            name = c["name_ar"] if self.lang == "ar" else c["name_fr"]
            icon = (c.get("emoji") or "").strip() or icons.get(c["id"], "•")
            b = QPushButton(f"{icon}\n{name}")
            b.setObjectName("catBtn")
            b.setCursor(Qt.PointingHandCursor)
            on = c["id"] == self.cat_id
            b.setStyleSheet(
                "background:#1769E8;color:#ffffff;border:1px solid #E9A23B;border-radius:6px;padding:8px 12px;font-weight:800;"
                if on else
                "background:#ffffff;color:#142B4A;border:1px solid #E3EAF4;border-radius:6px;padding:8px 12px;font-weight:800;"
            )
            b.clicked.connect(lambda _, i=c["id"]: self.set_cat(i))
            self.cat_row.addWidget(b)
        self.cat_row.addStretch()

    def set_cat(self, i):
        self.cat_id = i
        self.rebuild_cats()
        self._sync_cat_box()
        self.refresh_products()

    def refresh_products(self):
        while self.grid.count():
            w = self.grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        q = self.search.text()
        items = db.fetch_products(self.cat_id, q)
        avail = 900
        if hasattr(self, "prod_scroll") and self.prod_scroll.width() > 200:
            avail = self.prod_scroll.viewport().width()
        cols = max(3, min(6, avail // 168))
        for i, p in enumerate(items):
            card = ProductCard(p, self.lang, self.add_to_cart)
            self.grid.addWidget(card, i // cols, i % cols, Qt.AlignTop)
        self.grid_host.adjustSize()

    def build_cart(self):
        self.cart_panel.hide()

    def _kv(self, parent, label):
        r = QHBoxLayout()
        a = QLabel(label)
        a.setObjectName("sumLabel")
        b = QLabel(money(0, self.lang))
        b.setObjectName("sumValue")
        r.addWidget(a)
        r.addStretch()
        r.addWidget(b)
        parent.addLayout(r)
        return a, b

    def _kv_row(self, parent, label):
        """زوج (تسمية، قيمة) في صف أفقي بدون تمدّد — لصف الملخّص المضغوط."""
        r = QHBoxLayout()
        r.setSpacing(6)
        a = QLabel(label)
        a.setObjectName("sumLabel")
        b = QLabel(money(0, self.lang))
        b.setObjectName("sumValue")
        r.addWidget(a)
        r.addWidget(b)
        parent.addLayout(r)
        return a, b

    def add_to_cart(self, product, qty=None):
        unit = product.get("unit") or "قطعة"
        if qty is None:
            if db.unit_is_decimal(unit):
                dlg = QtyDialog(product, self.lang, self)
                if dlg.exec() != QDialog.Accepted:
                    return
                qty = dlg.qty()
            else:
                qty = 1.0
        if qty <= 0:
            return
        exp = (product.get("expiry_date") or "").strip()
        if exp:
            try:
                from datetime import date as _d
                ed = _d.fromisoformat(exp[:10])
                if ed < _d.today():
                    if QMessageBox.question(
                        self, "صلاحية", f"المنتج منتهي الصلاحية ({exp}). المتابعة؟"
                    ) != QMessageBox.Yes:
                        return
                elif (ed - _d.today()).days <= 30:
                    QMessageBox.information(self, "صلاحية", f"تنبيه: ينتهي في {exp}")
            except Exception:
                pass
        for it in self.cart:
            if it["id"] == product["id"]:
                it["qty"] += qty
                self.refresh_cart()
                return
        name = product["name_ar"] if self.lang == "ar" else product["name_fr"]
        self.cart.append({
            "id": product["id"], "name": name, "price": product["price"],
            "qty": qty, "emoji": product.get("emoji"), "unit": unit,
        })
        self.refresh_cart()

    def change_qty(self, idx, delta):
        if 0 <= idx < len(self.cart):
            self.cart[idx]["qty"] += delta
            if self.cart[idx]["qty"] <= 0:
                self.cart.pop(idx)
            self.refresh_cart()

    def remove_item(self, idx):
        if 0 <= idx < len(self.cart):
            self.cart.pop(idx)
            self.refresh_cart()

    def cart_totals(self):
        sub = sum(i["price"] * i["qty"] for i in self.cart)
        disc = self.discount
        taxable = max(0, sub - disc)
        tax = taxable * db.tax_rate()
        total = taxable + tax
        return sub, disc, tax, total

    def refresh_cart(self):
        n = len(self.cart)
        if hasattr(self, "ticket_stack"):
            self.ticket_stack.setCurrentIndex(0 if n == 0 else 1)
        else:
            self.empty_lbl.setVisible(n == 0)
            self.cart_table.setVisible(n > 0)
        self.cart_table.setRowCount(n)
        for i, it in enumerate(self.cart):
            qv = it["qty"]
            qtxt = f"{qv:.3f}".rstrip("0").rstrip(".") if abs(qv - int(qv)) > 0.0001 else str(int(qv))
            self.cart_table.setItem(i, 0, QTableWidgetItem(it["name"]))
            self.cart_table.setItem(i, 1, QTableWidgetItem(qtxt))
            self.cart_table.setItem(i, 2, QTableWidgetItem(f"{it['price']:.2f}"))
            self.cart_table.setItem(i, 3, QTableWidgetItem(f"{it['price']*it['qty']:.2f}"))
            delb = QPushButton("🗑")
            delb.setFixedWidth(38)
            delb.setToolTip("حذف هذا المنتج من السلة")
            delb.setStyleSheet(
                "background:#FDECEC;color:#DC4545;border:1px solid #DC4545;"
                "border-radius:6px;font-weight:800;")
            delb.clicked.connect(lambda _, idx=i: self.delete_cart_row(idx))
            self.cart_table.setCellWidget(i, 4, delb)
            self.cart_table.setRowHeight(i, max(32, self.font_size + 14))

        sub, disc, tax, total = self.cart_totals()
        if hasattr(self, "v_sub"):
            self.v_sub.setText(money(sub, self.lang))
            self.v_disc.setText(money(disc, self.lang))
            self.v_tax.setText(money(tax, self.lang))
        self.v_tot.setText(money(total, self.lang))
        # ملخص السطر وعدّاد الأسطر كما في صورة المرجع
        if hasattr(self, "line_sum"):
            if n:
                it0 = self.cart[0]
                q0 = it0["qty"]
                qtxt = (f"{q0:.3f}".rstrip("0").rstrip(".")
                        if abs(q0 - int(q0)) > 0.0001 else str(int(q0)))
                self.line_sum.setText(
                    f"{it0['name']} × {qtxt} = {money(it0['price'] * q0, self.lang)}")
            else:
                self.line_sum.setText("لا توجد عناصر" if self.lang == "ar" else "Panier vide")
        if hasattr(self, "count_chip"):
            arts = sum(it["qty"] for it in self.cart)
            arts_txt = f"{arts:g}"
            if self.lang == "ar":
                self.count_chip.setText(f"{n} سطر · {arts_txt} منتج")
            else:
                self.count_chip.setText(f"{n} lignes · {arts_txt} articles")

    def apply_scanned_code(self, code, from_scan=False):
        code = (code or "").strip()
        if not code:
            return
        #1) رمز QR بطاقة عميل → تحديد العميل (البيع الآجل يُسجّل في حسابه)
        cust = db.parse_customer_payload(code)
        if cust is not None:
            self.current_customer = cust
            self.update_cust_label()
            self.scan_beep()
            self.statusBar().showMessage(
                f"✅ تم تحديد العميل: {cust.get('name')} — "
                f"الدين {float(cust.get('debt') or 0):,.2f} د.ج · "
                f"أي بيع آجل سيُسجّل في حسابه", 7000)
            return
        p = db.find_by_barcode(code)
        if p:
            self.add_to_cart(p)
            self.scan_beep()
            self.statusBar().showMessage(f"باركود {code} → {p['name_ar']}", 2500)
            return
        self.search.setText(code)
        self.refresh_products()
        # مسجّل في السجلات لكنه معطّل: لا نافذة إضافة — رسالة توضيحية فقط
        rec = db.product_record_status(code)
        if rec is not None and not rec.get("active", 1):
            self.statusBar().showMessage(
                f"المنتج «{rec.get('name_ar') or ''}» مسجّل في السجلات لكنه معطّل — "
                "فعّله من صفحة المنتجات", 6000)
            return
        # باركود غير مسجّل: نافذة الإضافة فقط لصيغة باركود حقيقية
        # (أحرف/أرقام متصلة بلا مسافات) — الرموز النصية والروابط
        # (مثل QR بطاقة عميل) لا تفتح نافذة الإضافة.
        import re as _re
        looks_barcode = bool(_re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9\-_.]{2,}", code))
        if looks_barcode and self.can("products"):
            self.statusBar().showMessage(
                f"باركود {code} غير مسجّل — نافذة إضافة المنتج مفتوحة", 4000)
            self.edit_product(None, initial_barcode=code)
        else:
            self.statusBar().showMessage(f"غير موجود: {code}", 2500)

    def scan_beep(self):
        """نغمة تأكيد عند قراءة باركود منتج بنجاح."""
        try:
            QApplication.beep()
        except Exception:
            pass

    def try_barcode(self):
        code = self.search.text().strip()
        if not code:
            self.open_phone_scanner()
            return
        p = db.find_by_barcode(code)
        self.apply_scanned_code(code)
        if p:
            self.search.clear()

    def poll_phone_scans(self):
        for code in scanner_server.poll_codes():
            self.apply_scanned_code(code, from_scan=True)

    def open_phone_scanner(self):
        try:
            url = scanner_server.start()
        except scanner_server.ScannerStartError as exc:
            QMessageBox.warning(self, "الماسح غير متاح", str(exc))
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("الهاتف كقارئ باركود")
        dlg.setMinimumWidth(520)
        lay = QVBoxLayout(dlg)
        t = QLabel("مسح الباركود بكاميرا الهاتف")
        t.setStyleSheet("font-size:16px;font-weight:800;color:#142B4A;")
        lay.addWidget(t)

        usb_box = QLabel(
            "<b>1) كابل USB + كاميرا (أندرويد)</b><br>"
            "• وصّل الهاتف بكابل، فعّل <b>تصحيح USB</b> (خيارات المطوّر).<br>"
            "• اضغط الزر أدناه لربط المنفذ عبر ADB.<br>"
            "• على الهاتف افتح Chrome: <code>http://127.0.0.1:8765/</code><br>"
            "• اسمح للكاميرا وامسح الباركود.<br><br>"
            "<b>أو مشاركة الإنترنت USB:</b> من الهاتف فعّل USB tethering ثم استخدم رابط الواي فاي أدناه "
            "(عنوان يبدأ غالباً بـ 192.168.42).<br><br>"
            "<b>2) تطبيق ماسح HID:</b> تطبيقات تحول الكاميرا إلى لوحة مفاتيح عبر USB — "
            "ضع المؤشر في خانة البحث هنا ثم امسح.<br><br>"
            "<b>3) نفس الواي فاي:</b> الرابط التالي:"
        )
        usb_box.setWordWrap(True)
        usb_box.setTextFormat(Qt.RichText)
        lay.addWidget(usb_box)

        st = QLabel("")
        st.setWordWrap(True)
        usb_btn = QPushButton("ربط الهاتف عبر USB (ADB)")
        usb_btn.setStyleSheet("background:#1769E8;color:#ffffff;border:none;border-radius:10px;padding:10px;font-weight:800;")

        def do_adb():
            ok, msg = scanner_server.adb_reverse()
            if ok:
                st.setStyleSheet("color:#16A36A;font-weight:700;")
                st.setText("تم الربط. على الهاتف افتح: " + msg)
                usb_url.setText(msg)
                QApplication.clipboard().setText(msg)
            else:
                st.setStyleSheet("color:#DC4545;")
                st.setText(msg)

        usb_btn.clicked.connect(do_adb)
        lay.addWidget(usb_btn)
        lay.addWidget(st)

        usb_url = QLineEdit("")
        usb_url.setReadOnly(True)
        lay.addWidget(QLabel("رابط USB (بعد الربط):"))
        lay.addWidget(usb_url)

        lay.addWidget(QLabel("رابط الشبكة / الواي فاي:"))
        url_lbl = QLineEdit(url)
        url_lbl.setReadOnly(True)
        url_lbl.setStyleSheet("font-size:16px;padding:10px;font-weight:800;color:#142B4A;")
        lay.addWidget(url_lbl)
        extras = scanner_server.usb_tether_ips()
        if extras:
            lay.addWidget(QLabel("عناوين محتملة لـ USB tethering: " + "  |  ".join(
                f"http://{ip}:8765/" for ip in extras
            )))
        row = QHBoxLayout()
        copy = QPushButton("نسخ رابط الواي فاي")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(url))
        openb = QPushButton("تجربة من هذا الجهاز")
        openb.clicked.connect(lambda: __import__("webbrowser").open(url))
        row.addWidget(copy)
        row.addWidget(openb)
        lay.addLayout(row)
        close = QPushButton("حسناً")
        close.clicked.connect(dlg.accept)
        lay.addWidget(close)
        dlg.exec()

    def closeEvent(self, e):
        try:
            scanner_server.stop()
        finally:
            # Session cleanup must run even if a service cannot shut down.
            db.clear_current_user()  # signed-out != trusted no-context tooling
        super().closeEvent(e)

    def do_pay(self):
        if not self.cart:
            QMessageBox.information(self, "ALASIL", self.t("no_items"))
            return
        sub, disc, tax, total = self.cart_totals()
        dlg = PayDialog(total, self.lang, self, self.current_customer)
        m0 = getattr(self, "_force_pay_method", None)
        if m0:
            dlg.method = m0
        if dlg.exec() != QDialog.Accepted:
            return
        paid, method = dlg.values()
        if paid + 0.001 < total:
            QMessageBox.warning(self, "ALASIL", self.t("insufficient"))
            return
        if method == "credit":
            c = self.current_customer
            if not c:
                QMessageBox.warning(self, "ALASIL", "اختر عميلاً للبيع بالدين")
                return
            new_debt = float(c.get("debt") or 0) + total
            if new_debt > float(c.get("credit_limit") or 0) + 0.01:
                QMessageBox.warning(self, "ALASIL", "تجاوز سقف الدين لهذا العميل")
                return
            paid, change = 0.0, 0.0
        else:
            change = paid - total
        # ===== TPE (المرحلةD): التحصيل قبل تسجيل الفاتورة =====
        tpe_state, tpe_session, tpe_mgr = "skip", None, None
        if method == "card":
            tpe_state, tpe_session, tpe_mgr = self._tpe_collect(total)
            if tpe_state in ("blocked", "aborted"):
                return   # رسالة/جلسة معروضة — لا بيع (السلة تبقى كما هي)
        cid = self.current_customer["id"] if self.current_customer else None
        try:
            inv = db.save_sale(self.user["id"], self.cart, sub, disc, tax, total, paid, change, method, customer_id=cid)
        except ValueError as e:
            if tpe_state == "approved":
                self.statusBar().showMessage(
                    "⚠️ الدفعة معتمدة لكن تعذّر حفظ الفاتورة — الدفعة تبقى "
                    "معتمدة غير مرتبطة في قائمة الاسترداد للربط اللاحق "
                    "(السلة محفوظة، لا دفعة جديدة تلقائية).", 15000)
            QMessageBox.warning(self, "ALASIL", str(e))
            return
        except Exception as e:
            # أي فشل غير متوقع: تراجع كامل داخل save_sale — السلة كما هي
            if tpe_state == "approved":
                self.statusBar().showMessage(
                    "⚠️ الدفعة معتمدة لكن تعذّر حفظ الفاتورة — الدفعة تبقى "
                    "معتمدة غير مرتبطة في قائمة الاسترداد للربط اللاحق "
                    "(السلة محفوظة، لا دفعة جديدة تلقائية).", 15000)
            QMessageBox.critical(
                self, "ALASIL",
                f"تعذّر حفظ الفاتورة — لم يتغيّر أي شيء (تراجع كامل):\n{e}\n"
                f"Échec de l'enregistrement — aucune modification (rollback).")
            return
        if method == "credit" and self.current_customer:
            # الدين سُجِّل داخل معاملة البيع أعلاه — نحدّث العرض فقط
            self.current_customer = db.get_customer(self.current_customer["id"])
            self.update_cust_label()
            try:
                db.auto_reminder_for_credit(self.current_customer["id"], total, inv)
                self.statusBar().showMessage(
                    "🟢 أُنشئ تذكير واتساب لهذا الدين (موعد +7 أيام) — عدّله من صفحة «تذكيرات الديون»",
                    10000)
            except Exception as e:
                # الفاتورة والدين محفوظان — التذكير ميزة مساعدة تُبلَّغ لا تُبتلع
                self.statusBar().showMessage(
                    f"⚠️ حُفظت الفاتورة والدين — لكن تعذّر إنشاء التذكير التلقائي: {e}",
                    12000)
        if tpe_mgr is not None and tpe_session is not None:
            # المطابقة: ربط الفاتورة بالعملية المعتمدة (المتطلب13)
            try:
                tpe_mgr.link_invoice(tpe_session.idempotency_key, inv)
            except Exception as e:
                self.statusBar().showMessage(
                    f"⚠️ حُفظت الفاتورة {inv} — وتعذّر ربط عملية الدفع: {e}",
                    12000)
        if tpe_state in ("approved", "offline"):
            # قيد تدقيق مخرج الدفع (حالة + مفتاح العملية — بلا بيانات بطاقة)
            db.audit_event(
                "tpe.payment", entity="sales", entity_id=inv,
                user_id=self.user.get("id"),
                after={"state": tpe_state, "invoice": inv,
                       "key": getattr(tpe_session, "idempotency_key", None)},
                result="ok")
        self.last_invoice = inv
        QMessageBox.information(self, self.t("success"), f"{self.t('invoice')}: {inv}\n{self.t('change')}: {money(change, self.lang)}")
        sale, items = db.get_sale_by_invoice(inv)
        thermal = bool(getattr(dlg, "thermal_chk", None) and dlg.thermal_chk.isChecked())
        db.set_setting("print_thermal", "1" if thermal else "0")
        if thermal:
            receipt_mod.print_thermal_receipt(
                self, sale, items, self.user["display_name"], self.lang)
        else:
            receipt_mod.show_and_print(self, sale, items, self.user["display_name"], self.lang)
        self.cart = []
        self.refresh_cart()
        self.refresh_products()
        self.refresh_stats()
        self.reload_sales_table()

    # ===== TPE (المرحلةD): التحصيل + الاسترداد بعد الانهيار =====
    def _tpe_payments(self):
        """متجر الدفع المعزول (يُنشئ الجدول صراحة عند الإعداد فقط)."""
        return tpe_checkout.payments_store(db.APP_DIR)

    def _tpe_collect(self, total):
        """تحصيل دفعة بطاقة عبر TPE — يُعيد (state, session, manager).

        state: skip = TPE معطّل (بيع بلا جهاز كما اليوم) · approved =
        موافقة موثوقة (سجّل الفاتورة ثم link_invoice) · offline = تجاوز
        صريح بلا جهاز · aborted = إلغاء/فشل/مجهول — لا بيع · blocked =
        إعداد غير صالح — رسالة عُرضت ولا بيع.
        """
        try:
            cfg = (self.tpe_store.as_dict() if hasattr(self, "tpe_store")
                   else dict(PTERM_DEFAULTS))
        except ConfigError as e:
            QMessageBox.warning(
                self, "ALASIL",
                f"إعدادات TPE تالفة — لم يُسجَّل البيع:\n{e}\n"
                f"Réglages TPE corrompus — aucune vente enregistrée.")
            return "blocked", None, None
        if not tpe_checkout.is_enabled(cfg):
            return "skip", None, None
        try:
            store = self._tpe_payments()
            mgr = tpe_checkout.build_manager(cfg, store)
        except Exception as e:
            QMessageBox.critical(
                self, "ALASIL",
                f"إعداد TPE غير صالح — لم يُسجَّل البيع:\n{e}\n"
                f"Configuration TPE invalide — aucune vente enregistrée.")
            return "blocked", None, None
        # D3: منع دفعة جديدة لنفس العملية قبل التسوية — إذا وُجدت موافقة
        # معتمدة غير مرتبطة بفاتورة (اعتمد الدفع ثم تعذّر حفظ الفاتورة)،
        # دفعة بطاقة جديدة قد تُشكّل خصماً مزدوجاً. لا نجمع تلقائياً:
        # نعرض الأمر صراحةً ولا نستمر إلا بتأكيد صريح من المشغّل.
        try:
            pending_unlinked = store.list_approved_unlinked()
        except Exception:
            pending_unlinked = []
        if pending_unlinked:
            n = len(pending_unlinked)
            ask = QMessageBox.question(
                self, "TPE",
                f"يوجد {n} دفعة معتمدة غير مرتبطة بفاتورة (تعذّر حفظ "
                "الفاتورة سابقاً) — دفعة بطاقة جديدة الآن قد تخصم مرتين. "
                "فضّل ربط الدفعة المعتمدة بالفاتورة الصحيحة أو راجعها "
                "أولاً. هل تُصرّ على إنشاء دفعة جديدة؟\n\n"
                f"Il existe {n} paiement approuvé sans facture — un nouveau "
                "paiement par carte risque un double débit. Continuer ?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ask != QMessageBox.Yes:
                QMessageBox.warning(
                    self, "TPE",
                    "لم تُستَكمل دفعة جديدة — العملية السابقة المعتمدة "
                    "غير المرتبطة تبقى في قائمة الاسترداد للربط/التسوية "
                    "(لا حذف ولا إعادة إرسال تلقائي).")
                return "blocked", None, None
        dlg = TpePayDialog(total, self.lang, cfg, mgr, parent=self)
        dlg.exec()
        if dlg.offline:
            return "offline", None, None
        if (dlg.result() == QDialog.Accepted
                and dlg.session is not None
                and dlg.session.status is PaymentStatus.APPROVED):
            return "approved", dlg.session, mgr
        return "aborted", dlg.session, mgr

    def _tpe_recovery_check(self):
        """استرداد بعد الانهيار: أي عملية تحتاج تدخلاً تُعلَّن عند التشغيل.

        يشمل غير المنتهية (pending/timeout/error/unknown) **و** الموافقات
        المعتمدة غير المرتبطة بفواتير (approved-unlinked). لا إعادة إرسال
        تلقائية أبداً — فقط إعلان + مراجعة وربط يدوي (§المرحلةD / D3).
        """
        path = db.APP_DIR / tpe_checkout.PAYMENTS_FILE
        if not path.exists():
            return
        try:
            store = self._tpe_payments()
            rows = store.list_recovery()
        except Exception:
            return
        if not rows:
            return
        non_final = [r for r in rows
                     if r.get("recovery_group") == "non_final"]
        unlinked = [r for r in rows
                    if r.get("recovery_group") == "approved_unlinked"]

        def _fmt(r):
            amt = (r.get("amount_minor") or 0) / 100.0
            return (f"• {str(r.get('idempotency_key'))[:10]}… · "
                    f"{r.get('status')} · {amt:.2f} "
                    f"{r.get('currency') or ''}")

        lines = []
        if non_final:
            lines.append("[معلقة/مجهولة] — استعلم أو سجّل تسوية يدوياً:")
            lines += [_fmt(r) for r in non_final[:8]]
            if len(non_final) > 8:
                lines.append(f"… و{len(non_final) - 8} أخرى")
        if unlinked:
            lines.append("[معتمدة بلا فاتورة] — راجع الفاتورة الصحيحة "
                         "وسجِّل الربط (لا إعادة دفع):")
            lines += [_fmt(r) for r in unlinked[:8]]
            if len(unlinked) > 8:
                lines.append(f"… و{len(unlinked) - 8} أخرى")
        QMessageBox.warning(
            self, "TPE",
            "عمليات دفع تحتاج تدخلاً بعد الانهيار — لا إعادة إرسال "
            "تلقائية؛ راجعها وسجّل قراراً/تسوية/ربطاً يدوياً:\n\n"
            + "\n".join(lines) +
            "\n\nOpérations TPE en attente — aucune reprise automatique. "
            "Réconciliation manuelle requise.")

    def _apply_network(self):
        import net_sync
        net_sync.configure_client()
        m = net_sync.mode()
        if hasattr(self, "net_chip"):
            txt = {"server": "●  خادم الشبكة", "client": "●  متصل بالخادم"}.get(
                m, "●  وضع مستقل")
            self.net_chip.setText(txt)
            self.net_chip.setProperty("mode", m if m in ("server", "client") else "standalone")
            self.net_chip.style().unpolish(self.net_chip)
            self.net_chip.style().polish(self.net_chip)
        if m == "server":
            try:
                ok, port = net_sync.start_server()
                if ok:
                    self.statusBar().showMessage(
                        f"هذا الجهاز خادم الشبكة — المنفذ {port} — أدخل IP "
                        f"هذا الجهاز في الجهاز الآخر")
                else:
                    self.statusBar().showMessage(f"تعذر تشغيل الخادم: {port}")
            except Exception as e:
                self.statusBar().showMessage(f"تعذر تشغيل الخادم: {e}")
        elif m == "client":
            self.statusBar().showMessage("وضع عميل — البيانات من الخادم: " + db.get_setting("net_host", ""))
        else:
            self.statusBar().showMessage("وضع مستقل")

    def open_calculator(self):
        if self._calc is None:
            self._calc = Calculator(self)
        self._calc.show()
        self._calc.raise_()
        self._calc.activateWindow()

    def print_last(self):
        sale, items = (db.get_sale_by_invoice(self.last_invoice) if self.last_invoice else db.last_sale())
        if not sale:
            QMessageBox.information(self, "ALASIL", "لا توجد تذكرة للطباعة")
            return
        receipt_mod.show_and_print(self, sale, items, self.user["display_name"], self.lang)

    def first_allowed_page(self):
        for key, pg in getattr(self, "_nav_map", []):
            if self.can(key):
                return pg
        return 0

    def goto_page(self, p):
        key_for = None
        for key, pg in self._nav_map:
            if pg == p:
                key_for = key
                break
        if key_for and not self.can(key_for):
            QMessageBox.warning(self, "صلاحيات", "ليس لديك صلاحية لفتح هذا القسم. اطلب من المدير تفعيلها.")
            return
        self.pages.setCurrentIndex(p)
        title = "نقطة البيع"
        sub = ""
        for key, pg in self._nav_map:
            if pg == p:
                title = self.nav_label(key)
                sub = self.nav_label(key, other=True)
                break
        if hasattr(self, "page_chip"):
            self.page_chip.setText(title)
            if hasattr(self, "page_sub"):
                self.page_sub.setText(sub)
            self._fit_top()
        self.cart_panel.hide()
        if p == 1:
            self.reload_products_table()
        elif p == 2:
            self.reload_cats_table()
        elif p == 3:
            self.reload_sales_table()
        elif p == 4:
            self.reload_reports()
        elif p == 5:
            self.reload_customers()
        elif p == 6:
            self.reload_specs()
        elif p == 7:
            self.admin_hub.refresh_all()
        elif p == 8:
            self.reload_settings()
        elif p == 9:
            self.ws_page.reload()
        elif p == 11 and hasattr(self, "dash"):
            self.dash.refresh()

    def on_page(self, p):
        self.cart_panel.hide()
        # الشريط الجانبي ظاهر في كل الصفحات (كما في صورة المرجع — حتى نقطة البيع)
        checked = None
        for b, _key, page in getattr(self, "_nav_btns", []):
            b.setChecked(page == p)
            if page == p:
                checked = b
        # تمرير العنصر المحدّد إلى видه داخل قائمة الشريط الجانبي
        if checked is not None:
            for sc in self.side_bar.findChildren(QScrollArea):
                sc.ensureWidgetVisible(checked, 0, 40)
                break

    def do_return(self):
        self.goto_page(3)

    def focus_pos_search(self):
        self.search.setFocus()
        self.search.selectAll()
        self.open_catalog()

    def open_catalog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("بحث المنتجات  F3")
        dlg.resize(720, 520)
        lay = QVBoxLayout(dlg)
        cats = QWidget()
        row = QHBoxLayout(cats)
        self._cat_box = row
        for c in db.fetch_categories():
            b = QPushButton(c["name_ar"])
            b.setProperty("cat_id", c["id"])
            b.setCursor(Qt.PointingHandCursor)
            on = c["id"] == self.cat_id
            b.setStyleSheet(
                "background:#1769E8;color:#ffffff;border:1px solid #142B4A;border-radius:6px;padding:8px 14px;font-weight:800;"
                if on else
                "background:#1769E8;color:#DCE5F3;border:1px solid #142B4A;border-radius:6px;padding:8px 14px;font-weight:800;"
            )
            b.clicked.connect(lambda _, i=c["id"], d=dlg: (self.set_cat(i), None))
            row.addWidget(b)
        row.addStretch()
        lay.addWidget(cats)
        lay.addWidget(self.prod_scroll, 1)
        self.prod_scroll.show()
        self.refresh_products()
        dlg.exec()
        self.prod_scroll.setParent(self.pos_page)
        self.prod_scroll.hide()

    def _sync_cat_box(self):
        """تحديث تمييز الشريحة النشطة في نافذة F3 عند تغيير التصنيف."""
        if not hasattr(self, "_cat_box"):
            return
        for i in range(self._cat_box.count()):
            w = self._cat_box.itemAt(i).widget()
            if isinstance(w, QPushButton) and w.property("cat_id") is not None:
                on = int(w.property("cat_id")) == self.cat_id
                w.setStyleSheet(
                    "background:#1769E8;color:#ffffff;border:1px solid #142B4A;border-radius:6px;padding:8px 14px;font-weight:800;"
                    if on else
                    "background:#1769E8;color:#DCE5F3;border:1px solid #142B4A;border-radius:6px;padding:8px 14px;font-weight:800;"
                )

    def delete_cart_row(self, idx):
        """زر🗑 بجانب السطر في قائمة السلة: حذف المنتج من السلة."""
        self.remove_item(idx)

    def delete_selected_cart(self):
        r = self.cart_table.currentRow()
        if r < 0 and self.cart:
            r = len(self.cart) - 1
        self.remove_item(r)

    def edit_selected_qty(self):
        r = self.cart_table.currentRow()
        if r < 0 or r >= len(self.cart):
            QMessageBox.information(self, "كمية", "اختر سطراً من التذكرة")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("الكمية F4")
        f = QFormLayout(dlg)
        sp = QDoubleSpinBox(); sp.setRange(0.001, 1e7); sp.setDecimals(3)
        sp.setValue(float(self.cart[r]["qty"]))
        f.addRow("الكمية", sp)
        ok = QPushButton("موافق"); ok.clicked.connect(dlg.accept); f.addRow(ok)
        if dlg.exec() == QDialog.Accepted:
            self.cart[r]["qty"] = sp.value()
            if self.cart[r]["qty"] <= 0:
                self.cart.pop(r)
            self.refresh_cart()

    def ask_discount(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("خصم F2")
        f = QFormLayout(dlg)
        sp = QDoubleSpinBox(); sp.setRange(0, 1e7); sp.setDecimals(2)
        sp.setValue(float(self.discount or 0))
        f.addRow("قيمة الخصم", sp)
        ok = QPushButton("تطبيق"); ok.clicked.connect(dlg.accept); f.addRow(ok)
        if dlg.exec() == QDialog.Accepted:
            self.discount = sp.value()
            self.refresh_cart()

    def do_pay_method(self, method):
        self._force_pay_method = method
        self.do_pay()
        self._force_pay_method = None

    def lock_pos(self):
        """قفل الشاشة: الصورة الرسمية في الخلفية + فتح بـPIN/كلمة السر.

        الجلسة تبقى حيّة (السلة محفوظة) — وإغلاق البرنامج خيار صريح من الشاشة.
        """
        self.hide()
        dlg = LockScreen(self.user)
        if dlg.exec() == QDialog.Accepted:
            self.show()
            self.raise_()
            self.activateWindow()
            self.statusBar().showMessage("🔓 تم فتح القفل", 5000)
        else:
            self.close()

    def open_pos_more(self):
        m = QMenu(self)
        m.addAction("حاسبة", self.open_calculator)
        m.addAction("طباعة آخر تذكرة", self.print_last)
        m.addAction("سجل المبيعات", lambda: self.goto_page(3))
        m.addAction("ماسح الهاتف", self.open_phone_scanner)
        m.exec(QCursor.pos())

    def do_hold(self):
        if not self.cart:
            QMessageBox.information(self, "ALASIL", self.t("no_items"))
            return
        db.save_hold(self.user["id"], self.cart, self.discount)
        self.cart = []
        self.refresh_cart()
        QMessageBox.information(self, "ALASIL", self.t("held"))
        self.reload_holds()

    def clear_cart(self):
        self.cart = []
        self.refresh_cart()

    def _startup_alerts(self):
        """تنبيهات المخزون المنخفض وقرب انتهاء الصلاحية عند فتح البرنامج.

        نافذة صغيرة غير حاجبة (show وليس exec) حتى لا تعطّل التشغيل التلقائي
        أو الاختبارات — تُغلق نفسها بعد12 ثانية أو بزر «فهمت».
        """
        try:
            low = db.low_stock(10)
            exp = db.expiry_soon(30)
            if not low and not exp:
                return
            lines = []
            if low:
                names = "، ".join(str(p["name_ar"] or p.get("sku") or "?") for p in low[:4])
                lines.append(f"🔴 مخزون منخفض ({len(low)} منتج): {names}{'…' if len(low) > 4 else ''}")
            if exp:
                names = "، ".join(str(p["name_ar"] or "?") for p in exp[:4])
                lines.append(f"🟠 قربت الصلاحية ({len(exp)} منتج): {names}{'…' if len(exp) > 4 else ''}")
            self.statusBar().showMessage(
                f"تنبيهات: مخزون {len(low)} · صلاحية {len(exp)} — التفاصيل في صفحة التقارير", 15000)
            d = QDialog(self)
            d.setWindowTitle("تنبيهات المخزون")
            d.setModal(False)
            v = QVBoxLayout(d)
            t = QLabel("⚠️  تنبيهات عند فتح البرنامج")
            t.setStyleSheet("font-weight:900;font-size:16px;color:#E9A23B;")
            v.addWidget(t)
            body = QLabel("\n".join(lines))
            body.setWordWrap(True)
            body.setStyleSheet("color:#E9F1FE;font-size:14px;")
            v.addWidget(body)
            hint = QLabel("التفاصيل الكاملة في صفحة التقارير.")
            hint.setStyleSheet("color:#718096;font-size:12px;")
            v.addWidget(hint)
            ok = QPushButton("فهمت")
            ok.setStyleSheet(
                "background:#16A36A;color:white;border:none;border-radius:8px;"
                "padding:8px 26px;font-weight:800;")
            ok.clicked.connect(d.close)
            v.addWidget(ok, 0, Qt.AlignCenter)
            d.resize(470, 190)
            d.show()
            QTimer.singleShot(12000, d.close)
        except Exception:
            pass

    def refresh_stats(self):
        n, s = db.sales_today()
        sold = 0
        try:
            import database as _d
            conn = _d.get_conn()
            row = conn.execute(
                "SELECT COALESCE(SUM(qty),0) q FROM sale_items si JOIN sales sl ON sl.id=si.sale_id WHERE sl.status='completed'"
            ).fetchone()
            sold = int(row[0] if not hasattr(row, "keys") else row["q"])
            conn.close()
        except Exception:
            sold = 0
        try:
            profit = db.profit_report("day").get("net", 0)
        except Exception:
            profit = 0
        if hasattr(self, "stat_sales"):
            self.stat_sales._val.setText(f"{s:,.2f} د.ج")
            self.stat_inv._val.setText(str(n))
            self.stat_stock._val.setText(f"{sold:,}")
        if hasattr(self, "stat_profit"):
            self.stat_profit._val.setText(f"{profit:,.2f} د.ج")

    def build_products_page(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel(self.t("products"))
        title.setObjectName("pageTitle")
        add = QPushButton("+  " + self.t("add_product"))
        add.setStyleSheet("background:#1769E8;color:#ffffff;border:none;border-radius:12px;padding:8px 16px;font-weight:700;")
        add.clicked.connect(lambda: self.edit_product())
        lbls = QPushButton("🏷  " + self.t("labels"))
        lbls.setStyleSheet("background:#1769E8;color:white;border:none;border-radius:12px;padding:8px 16px;font-weight:700;")
        lbls.clicked.connect(self.open_labels_dialog)
        top.addWidget(title)
        top.addStretch()
        top.addWidget(lbls)
        top.addWidget(add)
        lay.addLayout(top)
        self.prod_table = QTableWidget(0, 12)
        self.prod_table.setHorizontalHeaderLabels(
            ["SKU", self.t("barcode"), self.t("name_ar"), self.t("category"),
             "تجزئة", "وحدة", "مخزون",
             "سعر الجملة", "وحدة الجملة", "حد الجملة", "انتهاء الصلاحية", ""]
        )
        hdr = self.prod_table.horizontalHeader()
        hdr.setMinimumSectionSize(44)
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        hdr.setSectionResizeMode(11, QHeaderView.Interactive)
        self.prod_table.setColumnWidth(11, 64)
        self.prod_table.setStyleSheet("")
        lay.addWidget(self.prod_table)
        self.prod_totals = QLabel()
        self.prod_totals.setWordWrap(True)
        self.prod_totals.setStyleSheet(
            "background:#1769E8;color:#ffffff;border-radius:14px;padding:12px 16px;font-weight:800;"
        )
        lay.addWidget(self.prod_totals)
        self.reload_products_table()
        return w

    def open_labels_dialog(self):
        """فتح نافذة طباعة ملصقات الباركود (50×20مم) للمنتج المحدد أو للكل."""
        import database as db
        from barcode_label import open_label_dialog
        products = db.fetch_products()
        if not products:
            return
        sel = None
        row = self.prod_table.currentRow()
        if row >= 0:
            it = self.prod_table.item(row, 1)  # عمود الباركود
            if it and it.text().strip():
                sel = it.text().strip()
        open_label_dialog(self, products, selected_barcode=sel)

    def reload_products_table(self):
        rows = db.all_products()
        self.prod_table.setRowCount(len(rows))
        for i, p in enumerate(rows):
            lock = "🔒 " if p.get("price_locked", 1) else ""
            exp = (p.get("expiry_date") or "").strip() or "—"
            wp = float(p.get("wholesale_price") or 0)
            wtxt = f"{wp:.2f}" if wp else "—"
            wun = (p.get("wholesale_unit") or p.get("unit") or "—")
            wmn = p.get("wholesale_min") or 0
            vals = [
                p.get("sku") or "", p.get("barcode") or "", p["name_ar"], p.get("cat_ar") or "",
                lock + f"{p['price']:.2f}", p.get("unit") or "", str(p.get("stock") or 0),
                wtxt, wun, str(wmn) if wp else "—", exp,
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 10 and p.get("expiry_date"):
                    try:
                        from datetime import date as _d
                        ed = _d.fromisoformat(str(p["expiry_date"])[:10])
                        if ed < _d.today():
                            it.setForeground(QColor("#DC4545"))
                        elif (ed - _d.today()).days <= 30:
                            it.setForeground(QColor("#E9A23B"))
                    except Exception:
                        pass
                self.prod_table.setItem(i, c, it)
            btn = QPushButton("✎")
            btn.clicked.connect(lambda _, x=p: self.edit_product(x))
            self.prod_table.setCellWidget(i, 11, btn)
        n = len(rows)
        active = [p for p in rows if p.get("active", 1)]
        val_sale = sum(float(p.get("price") or 0) * float(p.get("stock") or 0) for p in active)
        val_cost = sum(float(p.get("cost") or 0) * float(p.get("stock") or 0) for p in active)
        sum_prices = sum(float(p.get("price") or 0) for p in active)
        stock_qty = sum(float(p.get("stock") or 0) for p in active)
        if hasattr(self, "prod_totals"):
            self.prod_totals.setText(
                f"المنتجات: {n}   |   مجموع أسعار الوحدات: {sum_prices:,.2f} د.ج   |   "
                f"كمية المخزون: {stock_qty:g}   |   قيمة المخزون بسعر البيع: {val_sale:,.2f} د.ج   |   "
                f"قيمة المخزون بالتكلفة: {val_cost:,.2f} د.ج"
            )

    def edit_product(self, p=None, initial_barcode=None):
        if not self.can("products"):
            QMessageBox.warning(self, "صلاحيات", "الموظف لا يعدّل المنتجات. اطلب من المدير.")
            return
        try:
            self._edit_product_dialog(p, initial_barcode)
        except Exception as e:
            QMessageBox.critical(self, "منتج", f"تعذر فتح نافذة المنتج:\n{e}")

    def _edit_product_dialog(self, p=None, initial_barcode=None):
        dlg = QDialog(self)
        dlg.setWindowTitle(self.t("add_product") if not p else "تعديل منتج")
        geo = self.screen().availableGeometry() if self.screen() else None
        if geo:
            dlg.setMinimumSize(min(480, geo.width() - 40), min(360, geo.height() - 40))
            dlg.resize(min(780, geo.width() - 40), min(700, geo.height() - 40))
        else:
            dlg.setMinimumSize(480, 360)
            dlg.resize(720, 600)
        dlg.setModal(True)
        wrap = QVBoxLayout(dlg)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        outer = QVBoxLayout(inner)
        f = QFormLayout()
        outer.addLayout(f)
        sku = QLineEdit("" if not p else str(p.get("sku") or ""))
        bar = QLineEdit("" if not p else str(p.get("barcode") or ""))
        if initial_barcode and not p:
            bar.setText(str(initial_barcode))
        na = QLineEdit("" if not p else str(p.get("name_ar") or ""))
        nf = QLineEdit("" if not p else str(p.get("name_fr") or ""))
        cat = QComboBox()
        try:
            cats = [c for c in db.fetch_categories() if c["id"] != 1]
        except Exception:
            cats = []
        if not cats:
            cat.addItem("عام", 2)
        else:
            for c in cats:
                cat.addItem(c["name_ar"], c["id"])
        if p:
            idx = cat.findData(p.get("category_id"))
            if idx >= 0:
                cat.setCurrentIndex(idx)
        price = QDoubleSpinBox(); price.setRange(0, 1e7); price.setDecimals(2)
        price.setValue(float(p["price"]) if p else 0)
        cost = QDoubleSpinBox(); cost.setRange(0, 1e7); cost.setDecimals(2)
        cost.setValue(float(p.get("cost") or 0) if p else 0)
        # C1: أرصدة عشرية — QDoubleSpinBox(3) بدل QSpinBox + بلا int():
        # القيمة الأصلية (0.500 مثلاً) تظهر وتُحفظ كما هي دون تقريب.
        stock = QDoubleSpinBox(); stock.setRange(0, 10_000_000); stock.setDecimals(3)
        stock.setObjectName("stockSpin")
        stock.setValue(float(p.get("stock") or 0) if p else 0)
        unit = QComboBox(); unit.setEditable(True)
        try:
            units = db.list_units()
        except Exception:
            units = []
        if not units:
            for name in ("قطعة", "علبة", "كيس", "كلغ", "عرام", "متر"):
                unit.addItem(name)
        else:
            for u in units:
                unit.addItem(u["name_ar"], u)
        if p and p.get("unit"):
            i = unit.findText(p["unit"])
            if i >= 0:
                unit.setCurrentIndex(i)
            else:
                unit.setEditText(p["unit"])
        else:
            i = unit.findText("قطعة")
            if i >= 0:
                unit.setCurrentIndex(i)
        emoji = QLineEdit(p["emoji"] if p else "📦")
        for lab, wdg in [
            ("SKU", sku), (self.t("barcode"), bar), (self.t("name_ar"), na),
            ("Nom FR", nf), (self.t("category"), cat), ("سعر التجزئة", price),
            (self.t("cost"), cost),
            (self.t("stock"), stock), (self.t("unit"), unit), ("أيقونة", emoji),
        ]:
            f.addRow(lab, wdg)
        exp_on = QCheckBox("لهذا المنتج تاريخ انتهاء صلاحية")
        exp = QDateEdit()
        exp.setCalendarPopup(True)
        exp.setDisplayFormat("yyyy-MM-dd")
        exp.setDate(QDate.currentDate().addMonths(6))
        ed = (p.get("expiry_date") or "").strip() if p else ""
        if ed:
            qd = QDate.fromString(ed[:10], "yyyy-MM-dd")
            if qd.isValid():
                exp.setDate(qd)
                exp_on.setChecked(True)
        exp.setEnabled(exp_on.isChecked())
        exp_on.toggled.connect(exp.setEnabled)
        f.addRow(exp_on)
        f.addRow("تاريخ الانتهاء", exp)

        ws_box = QGroupBox("البيع بالجملة — السعر ووحدة الجملة")
        ws_box.setStyleSheet(
            "QGroupBox{font-weight:800;color:#E9F1FE;border:2px solid #16A36A;"
            "border-radius:10px;margin-top:10px;padding:12px;}"
            "QGroupBox::title{subcontrol-origin:margin;right:12px;padding:0 6px;color:#142B4A;}"
        )
        ws_f = QFormLayout(ws_box)
        ws_on = QCheckBox("تفعيل البيع بالجملة لهذا المنتج")
        wp0 = float(p.get("wholesale_price") or 0) if p else 0
        ws_on.setChecked(bool(p and wp0 > 0) or not p)
        wprice = QDoubleSpinBox(); wprice.setRange(0, 1e7); wprice.setDecimals(2)
        wprice.setSuffix(" د.ج")
        if wp0:
            wprice.setValue(wp0)
        elif p:
            wprice.setValue(round(float(p["price"]) * 0.85, 2))
        wmin = QDoubleSpinBox(); wmin.setRange(0, 1e7); wmin.setDecimals(3)
        wmin.setValue(float(p.get("wholesale_min") or 5) if p else 5)
        wunit = QComboBox(); wunit.setEditable(True)
        for name in ("قطعة", "علبة", "كيس", "كلغ", "عرام", "متر", "كرتون", "صندوق"):
            wunit.addItem(name)
        wu0 = (p.get("wholesale_unit") or p.get("unit") or "قطعة") if p else "قطعة"
        iwu = wunit.findText(wu0)
        if iwu >= 0:
            wunit.setCurrentIndex(iwu)
        else:
            wunit.setEditText(wu0)
        hint = QLabel("وحدة الجملة قد تختلف عن التجزئة (مثلاً قطعة للبيع وكرتون للجملة). إن بقي السعر 0 يُحسب 85٪ من التجزئة.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#718096;font-size:13px;")
        def fill_ws():
            if ws_on.isChecked() and wprice.value() <= 0 and price.value() > 0:
                wprice.setValue(round(price.value() * 0.85, 2))
            on = ws_on.isChecked()
            wprice.setEnabled(on)
            wmin.setEnabled(on)
            wunit.setEnabled(on)
        ws_on.toggled.connect(fill_ws)
        price.valueChanged.connect(lambda _: fill_ws() if ws_on.isChecked() and not (p and wp0) else None)
        fill_ws()
        ws_f.addRow(ws_on)
        ws_f.addRow("سعر الجملة", wprice)
        ws_f.addRow("وحدة الجملة", wunit)
        ws_f.addRow("الحد الأدنى للكمية", wmin)
        ws_f.addRow(hint)
        outer.addWidget(ws_box)
        is_admin = (self.user.get("role") == "admin")
        locked = bool(p and p.get("price_locked", 1))
        unlock_flag = {"ok": not locked}
        if p and locked:
            for wdg in (price, cost, wprice, wmin):
                wdg.setEnabled(False)
            warn = QLabel("🔒 أسعار هذا المنتج محمية. الموظف لا يغيّرها. المدير يفك القفل بكلمة السر.")
            warn.setWordWrap(True)
            warn.setStyleSheet("color:#D08A22;font-weight:700;")
            f.addRow(warn)
            if is_admin:
                ubtn = QPushButton("فك حماية السعر (كلمة سر المدير)")
                def do_unlock():
                    pin_d = QDialog(dlg)
                    pin_d.setWindowTitle("PIN")
                    fl = QFormLayout(pin_d)
                    pe = QLineEdit(); pe.setEchoMode(QLineEdit.Password)
                    fl.addRow("كلمة سر المدير", pe)
                    okb = QPushButton("تأكيد")
                    def chk():
                        u = db.authenticate_user("admin", pe.text())
                        if not u:
                            u = db.authenticate_user(self.user.get("username") or "", pe.text())
                        if u and u.get("role") == "admin":
                            unlock_flag["ok"] = True
                            for wdg in (price, cost, wprice, wmin):
                                wdg.setEnabled(True)
                            pin_d.accept()
                        else:
                            QMessageBox.warning(pin_d, "حماية", "رمز غير صحيح أو ليس مديراً")
                    okb.clicked.connect(chk)
                    fl.addRow(okb)
                    pin_d.exec()
                ubtn.clicked.connect(do_unlock)
                f.addRow(ubtn)
        save = QPushButton(self.t("save"))
        save.setStyleSheet("background:#1769E8;color:#ffffff;padding:8px;border-radius:8px;")

        def go():
            if not na.text().strip():
                QMessageBox.warning(dlg, "منتج", "أدخل اسم المنتج")
                return
            cid = cat.currentData()
            if cid is None and cat.count():
                cid = cat.itemData(0)
            if cid is None:
                cid = 1
            data = {
                "sku": sku.text().strip(), "barcode": bar.text().strip(),
                "name_ar": na.text().strip(), "name_fr": (nf.text().strip() or na.text().strip()),
                "category_id": cid, "price": price.value(), "cost": cost.value(),
                "stock": stock.value(), "unit": unit.currentText().strip() or "قطعة", "emoji": emoji.text() or "📦",
                "wholesale_price": (wprice.value() or round(price.value() * 0.85, 2)) if ws_on.isChecked() else 0,
                "wholesale_min": wmin.value() if ws_on.isChecked() else 0,
                "wholesale_unit": wunit.currentText().strip() if ws_on.isChecked() else "",
                "price_locked": 1,
                "unlock_prices": bool(unlock_flag["ok"] and is_admin),
                "expiry_date": exp.date().toString("yyyy-MM-dd") if exp_on.isChecked() else "",
            }
            if p and locked and not unlock_flag["ok"]:
                data["unlock_prices"] = False
            try:
                db.upsert_product(data, p["id"] if p else None)
            except Exception as err:
                QMessageBox.critical(dlg, "منتج", f"تعذر الحفظ:\n{err}")
                return
            dlg.accept()
            self.reload_products_table()
            self.refresh_products()
            self.refresh_stats()
            self.rebuild_cats()
            QMessageBox.information(self, "منتج", "تم حفظ المنتج")

        save.clicked.connect(go)
        outer.addWidget(save)
        scroll.setWidget(inner)
        wrap.addWidget(scroll, 1)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        dlg.exec()

    def build_sales_page(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(10)
        title = QLabel("قسم الفاتورة")
        title.setObjectName("pageTitle")
        lay.addWidget(title)
        lay.addWidget(QLabel("نماذج الفاتورة — اختر النموذج ثم معاينة أو طباعة"))
        tpl_row = QHBoxLayout()
        self.inv_tpl = db.get_setting("invoice_template", "teal") or "teal"
        self._tpl_btns = []
        for t in receipt_mod.TEMPLATES:
            b = QPushButton(t["name"] + "\n" + t["desc"])
            b.setCheckable(True)
            b.setMinimumHeight(64)
            b.setChecked(t["id"] == self.inv_tpl)
            b.setToolTip("اختر النموذج — تُفتح معاينته فوراً")
            b.clicked.connect(lambda _, i=t["id"]: self.set_invoice_template(i))
            tpl_row.addWidget(b)
            self._tpl_btns.append((t["id"], b))
        self._style_tpl_buttons()
        lay.addLayout(tpl_row)
        prev = QHBoxLayout()
        pv = QPushButton("معاينة النموذج")
        pv.clicked.connect(self.preview_invoice_template)
        pr = QPushButton("طباعة الفاتورة المحددة بالنموذج")
        pr.clicked.connect(self.print_selected_invoice)
        prev.addWidget(pv)
        prev.addWidget(pr)
        lay.addLayout(prev)
        bar = QHBoxLayout()
        self.inv_search = QLineEdit()
        self.inv_search.setPlaceholderText("بحث رقم فاتورة / تاريخ...")
        self.inv_search.textChanged.connect(self.reload_sales_table)
        bar.addWidget(self.inv_search, 1)
        go_pos = QPushButton("فاتورة بيع جديدة")
        go_pos.clicked.connect(lambda: self.goto_page(0))
        bar.addWidget(go_pos)
        lay.addLayout(bar)
        split = QSplitter(Qt.Horizontal)
        self.sales_table = QTableWidget(0, 9)
        self.sales_table.setHorizontalHeaderLabels(
            [self.t("invoice"), "Date", self.t("total"), self.t("paid"), "الحالة", "طريقة", "طباعة", "إرجاع", "حذف"]
        )
        shdr = self.sales_table.horizontalHeader()
        shdr.setMinimumSectionSize(56)
        shdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        shdr.setSectionResizeMode(0, QHeaderView.Stretch)
        shdr.setSectionResizeMode(6, QHeaderView.Interactive)
        shdr.setSectionResizeMode(7, QHeaderView.Interactive)
        shdr.setSectionResizeMode(8, QHeaderView.Interactive)
        self.sales_table.setColumnWidth(6, 56)
        self.sales_table.setColumnWidth(7, 56)
        self.sales_table.setColumnWidth(8, 56)
        self.sales_table.setStyleSheet("")
        self.sales_table.itemSelectionChanged.connect(self.show_invoice_detail)
        split.addWidget(self.sales_table)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.addWidget(QLabel("تفاصيل الفاتورة"))
        self.inv_detail = QLabel("اختر فاتورة لعرض البنود")
        self.inv_detail.setWordWrap(True)
        rl.addWidget(self.inv_detail)
        self.inv_items = QTableWidget(0, 4)
        self.inv_items.setHorizontalHeaderLabels(["صنف", "كمية", "سعر", "مجموع"])
        self.inv_items.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        rl.addWidget(self.inv_items, 1)
        # أزرار قسم الفاتورة: إرجاع (يرجع الكميات للمخزون) + حذف نهائي
        irow = QHBoxLayout()
        rbtn = QPushButton("↩  إرجاع الفاتورة")
        rbtn.setToolTip("خصم بنود الفاتورة وإعادة الكميات إلى المخزون")
        rbtn.clicked.connect(self._return_selected_invoice)
        irow.addWidget(rbtn)
        dbtn = QPushButton("🗑  حذف الفاتورة")
        dbtn.setToolTip("حذف الفاتورة نهائياً مع إعادة المخزون")
        dbtn.setStyleSheet(
            "background:#DC4545;color:white;border:none;border-radius:8px;padding:8px;font-weight:800;")
        dbtn.clicked.connect(self._delete_selected_invoice)
        irow.addWidget(dbtn)
        rl.addLayout(irow)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([760, 440])
        lay.addWidget(split, 1)
        self.reload_sales_table()
        return w

    def reload_sales_table(self):
        rows = db.recent_sales(200)
        q = (self.inv_search.text().strip() if hasattr(self, "inv_search") else "").lower()
        if q:
            rows = [s for s in rows if q in str(s.get("invoice_no") or "").lower() or q in str(s.get("created_at") or "")]
        self.sales_table.setColumnCount(9)
        self.sales_table.setHorizontalHeaderLabels(
            [self.t("invoice"), "Date", self.t("total"), self.t("paid"), "الحالة", "طريقة", "طباعة", "إرجاع", "حذف"]
        )
        self.sales_table.setRowCount(len(rows))
        self._sales_rows = rows
        for i, s in enumerate(rows):
            st = {"completed": "مكتمل", "returned": "مرتجع", "held": "معلّق"}.get(s.get("status"), s.get("status"))
            vals = [s["invoice_no"], s["created_at"], f"{s['total']:.2f}", f"{s['paid']:.2f}", st, s["payment_method"] or ""]
            for c, v in enumerate(vals):
                self.sales_table.setItem(i, c, QTableWidgetItem(str(v)))
            pb = QPushButton("🖨")
            pb.clicked.connect(lambda _, inv=s["invoice_no"]: self.print_invoice(inv))
            self.sales_table.setCellWidget(i, 6, pb)
            rb = QPushButton("↩")
            rb.setEnabled(s.get("status") != "returned")
            rb.setToolTip("إرجاع الفاتورة وإعادة الكميات للمخزون")
            rb.clicked.connect(lambda _, inv=s["invoice_no"]: self.return_invoice(inv))
            self.sales_table.setCellWidget(i, 7, rb)
            # حذف الفاتورة — معطّل للمرتجع (مخزونها سبق إعادته)
            dbtn = QPushButton("🗑")
            dbtn.setEnabled(s.get("status") != "returned")
            dbtn.setToolTip("حذف الفاتورة نهائياً مع إعادة المخزون")
            dbtn.clicked.connect(lambda _, inv=s["invoice_no"]: self.delete_invoice(inv))
            self.sales_table.setCellWidget(i, 8, dbtn)

    def show_invoice_detail(self):
        r = self.sales_table.currentRow()
        rows = getattr(self, "_sales_rows", [])
        if r < 0 or r >= len(rows):
            return
        inv = rows[r]["invoice_no"]
        sale, items = db.get_sale_by_invoice(inv)
        if not sale:
            return
        self.inv_detail.setText(
            "فاتورة {no}\nالتاريخ: {dt}\nالإجمالي: {tot:.2f} د.ج   المدفوع: {paid:.2f}\nالطريقة: {pm}   الحالة: {st}".format(
                no=sale["invoice_no"], dt=sale["created_at"], tot=sale["total"],
                paid=sale["paid"], pm=sale.get("payment_method") or "—", st=sale.get("status"),
            )
        )
        self.inv_items.setRowCount(len(items or []))
        for i, it in enumerate(items or []):
            for c, v in enumerate([it.get("name"), it.get("qty"), it.get("price"), it.get("total")]):
                self.inv_items.setItem(i, c, QTableWidgetItem(str(v)))

    def set_invoice_template(self, tid):
        self.inv_tpl = tid
        db.set_setting("invoice_template", tid)
        for i, b in self._tpl_btns:
            b.setChecked(i == tid)
        self._style_tpl_buttons()
        # تغذية راجعة واضحة: فتح معاينة النموذج المختار فوراً
        self.preview_invoice_template()

    def _style_tpl_buttons(self):
        """تمييز النموذج المحدّد بوضوح (حالة checked بلا زخرفة في QSS)."""
        for tid, b in self._tpl_btns:
            if b.isChecked():
                b.setStyleSheet(
                    "background:#1769E8;color:#ffffff;border:2px solid #142B4A;"
                    "border-radius:8px;font-weight:900;padding:6px;")
            else:
                b.setStyleSheet(
                    "background:#ffffff;color:#142B4A;border:1px solid #E3EAF4;"
                    "border-radius:8px;font-weight:700;padding:6px;")

    def preview_invoice_template(self):
        sale, items = None, []
        r = self.sales_table.currentRow() if hasattr(self, "sales_table") else -1
        rows = getattr(self, "_sales_rows", [])
        if 0 <= r < len(rows):
            sale, items = db.get_sale_by_invoice(rows[r]["invoice_no"])
        if not sale:
            sale, items = receipt_mod.sample_sale()
        receipt_mod.show_and_print(
            self, sale, items, self.user["display_name"], self.lang, template=self.inv_tpl
        )

    def print_selected_invoice(self):
        r = self.sales_table.currentRow()
        rows = getattr(self, "_sales_rows", [])
        if r < 0 or r >= len(rows):
            QMessageBox.information(self, "فاتورة", "اختر فاتورة من الجدول أو استخدم معاينة النموذج")
            return
        self.print_invoice(rows[r]["invoice_no"])

    def print_invoice(self, inv):
        sale, items = db.get_sale_by_invoice(inv)
        if sale:
            receipt_mod.show_and_print(
                self, sale, items, self.user["display_name"], self.lang,
                template=getattr(self, "inv_tpl", None),
            )

    def return_invoice(self, inv):
        if QMessageBox.question(self, "إرجاع", f"إرجاع الفاتورة {inv} وإعادة المخزون؟") != QMessageBox.Yes:
            return
        if db.return_sale(inv):
            QMessageBox.information(self, "ALASIL", "تم الإرجاع وإعادة الكميات للمخزون")
            self.reload_sales_table()
            self.refresh_products()
            self.refresh_stats()
            self.reload_reports()
        else:
            QMessageBox.warning(self, "ALASIL", "لا يمكن إرجاع هذه الفاتورة")

    def delete_invoice(self, inv):
        """حذف الفاتورة نهائياً: يُرجع الكميات للمخزون ويعكس الحركات ثم يحذف."""
        if QMessageBox.question(
            self, "حذف الفاتورة",
            f"حذف الفاتورة {inv} نهائياً مع إعادة المخزون؟\nلا يمكن التراجع عن هذا الإجراء.",
        ) != QMessageBox.Yes:
            return
        if db.delete_sale(inv):
            QMessageBox.information(self, "ALASIL", "تم حذف الفاتورة وإعادة الكميات للمخزون")
            self.reload_sales_table()
            self.refresh_products()
            self.refresh_stats()
            self.reload_reports()
        else:
            QMessageBox.warning(self, "ALASIL", "لا يمكن حذف هذه الفاتورة")

    def _selected_invoice(self):
        r = self.sales_table.currentRow() if hasattr(self, "sales_table") else -1
        rows = getattr(self, "_sales_rows", [])
        if 0 <= r < len(rows):
            return rows[r]["invoice_no"]
        return None

    def _return_selected_invoice(self):
        inv = self._selected_invoice()
        if not inv:
            QMessageBox.information(self, "فاتورة", "اختر فاتورة من الجدول أولاً")
            return
        self.return_invoice(inv)

    def _delete_selected_invoice(self):
        inv = self._selected_invoice()
        if not inv:
            QMessageBox.information(self, "فاتورة", "اختر فاتورة من الجدول أولاً")
            return
        self.delete_invoice(inv)

    def build_cats_page(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel("التصنيفات")
        title.setObjectName("pageTitle")
        title.setObjectName("pageTitle")
        add = QPushButton("+ تصنيف جديد")
        add.setStyleSheet("background:#1769E8;color:#ffffff;border:none;border-radius:12px;padding:8px 16px;font-weight:700;")
        add.clicked.connect(lambda: self.edit_category())
        top.addWidget(title); top.addStretch(); top.addWidget(add)
        lay.addLayout(top)
        self.cat_table = QTableWidget(0, 4)
        self.cat_table.setHorizontalHeaderLabels(["#", "العربية", "Français", ""])
        self.cat_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.cat_table.setStyleSheet("")
        lay.addWidget(self.cat_table)
        hint = QLabel("التصنيفات تظهر في شريط نقطة البيع. المنتجات الجديدة تُربط بتصنيف من هنا.")
        hint.setStyleSheet("color:#718096;")
        lay.addWidget(hint)
        self.reload_cats_table()
        return w

    def reload_cats_table(self):
        rows = db.fetch_categories()
        self.cat_table.setRowCount(len(rows))
        for i, c in enumerate(rows):
            self.cat_table.setItem(i, 0, QTableWidgetItem(str(c["id"])))
            self.cat_table.setItem(i, 1, QTableWidgetItem(c["name_ar"]))
            self.cat_table.setItem(i, 2, QTableWidgetItem(c["name_fr"]))
            box = QWidget()
            h = QHBoxLayout(box); h.setContentsMargins(0, 0, 0, 0)
            e = QPushButton("✎"); e.clicked.connect(lambda _, x=c: self.edit_category(x))
            d = QPushButton("✕"); d.setEnabled(c["id"] != 1)
            d.clicked.connect(lambda _, x=c["id"]: self.del_category(x))
            h.addWidget(e); h.addWidget(d)
            self.cat_table.setCellWidget(i, 3, box)

    def edit_category(self, c=None):
        dlg = QDialog(self); dlg.setWindowTitle("تصنيف"); dlg.setMinimumWidth(340)
        f = QFormLayout(dlg)
        ar = QLineEdit(c["name_ar"] if c else "")
        fr = QLineEdit(c["name_fr"] if c else "")
        col = QLineEdit(c["color"] if c else "#1769E8")
        f.addRow("العربية", ar); f.addRow("Français", fr); f.addRow("لون", col)
        s = QPushButton(self.t("save"))
        s.setStyleSheet("background:#1769E8;color:#ffffff;padding:8px;border-radius:8px;")
        def go():
            if not ar.text().strip():
                return
            db.upsert_category(ar.text().strip(), fr.text().strip() or ar.text(), col.text(), c["id"] if c else None)
            dlg.accept()
            self.reload_cats_table()
            self.rebuild_cats()
            self.refresh_products()
            self.reload_products_table()
        s.clicked.connect(go); f.addRow(s); dlg.exec()

    def del_category(self, cid):
        if QMessageBox.question(self, "حذف", "حذف التصنيف؟ المنتجات تُنقل إلى مواد غذائية.") != QMessageBox.Yes:
            return
        db.delete_category(cid)
        if self.cat_id == cid:
            self.cat_id = 1
        self.reload_cats_table()
        self.rebuild_cats()
        self.refresh_products()
        self.reload_products_table()

    def build_reports_page(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(10)
        self.rep_title = QLabel(self.t("reports"))
        self.rep_title.setObjectName("pageTitle")
        rep_head = QHBoxLayout()
        rep_head.addWidget(self.rep_title)
        rep_head.addStretch()
        csv_btn = QPushButton("📥  تصدير CSV")
        pdf_btn = QPushButton("📄  تصدير PDF")
        csv_btn.setStyleSheet("background:#1769E8;color:#ffffff;border:none;border-radius:10px;padding:8px 16px;font-weight:700;")
        pdf_btn.setStyleSheet("background:#16A36A;color:white;border:none;border-radius:10px;padding:8px 16px;font-weight:700;")
        csv_btn.clicked.connect(self.export_reports_csv)
        pdf_btn.clicked.connect(self.export_reports_pdf)
        rep_head.addWidget(csv_btn)
        rep_head.addWidget(pdf_btn)
        lay.addLayout(rep_head)
        self.rep_summary = QLabel()
        self.rep_summary.setWordWrap(True)
        self.rep_summary.setStyleSheet("background:#ffffff;border:1px solid #E3EAF4;border-radius:4px;padding:16px;color:#142B4A;")
        lay.addWidget(self.rep_summary)
        self.rep_cat = QTableWidget(0, 3)
        self.rep_cat.setHorizontalHeaderLabels(["التصنيف", "المبيعات", "عدد الأسطر"])
        self.rep_cat.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.rep_cat.setStyleSheet("")
        lay.addWidget(self.rep_cat)
        self.rep_low = QTableWidget(0, 3)
        self.rep_low.setHorizontalHeaderLabels(["منتج ناقص", "المخزون", "سعر"])
        self.rep_low.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.rep_low.setStyleSheet("")
        lay.addWidget(self.rep_low)
        return w

    def reload_reports(self):
        r = db.report_overview()
        pay = "، ".join(f"{x.get('payment_method')}: {x['s']:.0f} ({x['n']})" for x in r["by_pay"]) or "—"
        self.rep_summary.setText(
            f"<b>اليوم:</b> {r['today_n']} فاتورة — {r['today_s']:,.2f} د.ج<br>"
            f"<b>كل المبيعات:</b> {r['all_n']} — {r['all_s']:,.2f} د.ج<br>"
            f"<b>حسب الدفع:</b> {pay}"
        )
        self.rep_cat.setRowCount(len(r["by_cat"]))
        for i, x in enumerate(r["by_cat"]):
            self.rep_cat.setItem(i, 0, QTableWidgetItem(x["name_ar"]))
            self.rep_cat.setItem(i, 1, QTableWidgetItem(f"{x['s']:.2f}"))
            self.rep_cat.setItem(i, 2, QTableWidgetItem(str(x["n"])))
        self.rep_low.setRowCount(len(r["low"]))
        for i, p in enumerate(r["low"]):
            self.rep_low.setItem(i, 0, QTableWidgetItem(p["name_ar"]))
            self.rep_low.setItem(i, 1, QTableWidgetItem(str(p["stock"])))
            self.rep_low.setItem(i, 2, QTableWidgetItem(f"{p['price']:.2f}"))

    # ------------------------------------------------------------------
    # تصدير التقارير (CSV / PDF) — P0
    # ------------------------------------------------------------------
    @staticmethod
    def _table_matrix(t):
        """تحويل جدول QTableWidget إلى (عناوين، صفوف) نصية."""
        headers = []
        for c in range(t.columnCount()):
            it = t.horizontalHeaderItem(c)
            headers.append(it.text() if it else "")
        rows = []
        for r in range(t.rowCount()):
            rows.append([(t.item(r, c).text() if t.item(r, c) else "") for c in range(t.columnCount())])
        return headers, rows

    def _report_bundles(self):
        """مقاطع التقرير: [(عنوان، جدول)] + ملخص نصي."""
        return [
            ("المبيعات حسب التصنيف", self.rep_cat),
            ("المخزون المنخفض", self.rep_low),
        ]

    def export_reports_csv(self):
        """حفظ تقارير الصفحة كملف CSV (UTF-8+BOM ليقرأه Excel بالعربية)."""
        try:
            from PySide6.QtWidgets import QFileDialog
            import csv as csv_mod
            default = str(Path.home() / "alasil_reports.csv")
            path, _ = QFileDialog.getSaveFileName(
                self, "تصدير التقارير CSV", default, "CSV (*.csv)")
            if not path:
                return
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv_mod.writer(f)
                w.writerow(["ALASIL POS — تقرير", time.strftime("%Y-%m-%d %H:%M")])
                w.writerow([])
                summary = (self.rep_summary.text()
                           .replace("<br>", "\n").replace("<b>", "").replace("</b>", ""))
                w.writerow(["الملخص"])
                for line in summary.splitlines():
                    w.writerow([line])
                w.writerow([])
                for title, tbl in self._report_bundles():
                    headers, rows = self._table_matrix(tbl)
                    w.writerow([title])
                    w.writerow(headers)
                    w.writerows(rows)
                    w.writerow([])
            self.statusBar().showMessage(f"تم حفظ ملف CSV: {path}", 8000)
        except Exception as e:
            QMessageBox.warning(self, "تصدير CSV", f"تعذّر التصدير:\n{e}")

    def export_reports_pdf(self):
        """حفظ تقارير الصفحة كملف PDF (جدول منسّق)."""
        try:
            from PySide6.QtWidgets import QFileDialog
            from PySide6.QtPrintSupport import QPrinter
            from PySide6.QtGui import QTextDocument
            default = str(Path.home() / "alasil_reports.pdf")
            path, _ = QFileDialog.getSaveFileName(
                self, "تصدير التقارير PDF", default, "PDF (*.pdf)")
            if not path:
                return

            def sec_html(title, tbl):
                headers, rows = self._table_matrix(tbl)
                out = [f"<h3>{title}</h3>",
                       "<table border='1' cellspacing='0' cellpadding='5' "
                       "style='border-collapse:collapse;width:100%;font-size:12px;'>",
                       "<tr style='background:#1769E8;color:#ffffff;'>"]
                out += [f"<th>{h}</th>" for h in headers]
                out.append("</tr>")
                for i, row in enumerate(rows):
                    bg = "#F3F6FC" if i % 2 else "#ffffff"
                    out.append(f"<tr style='background:{bg};'>")
                    out += [f"<td>{c}</td>" for c in row]
                    out.append("</tr>")
                out.append("</table><br>")
                return "".join(out)

            summary = (self.rep_summary.text()
                       .replace("<br>", "\n").replace("<b>", "<b>").replace("</b>", "</b>"))
            html = (
                "<div style='font-family:Arial;direction:rtl;'>"
                f"<h2 style='color:#142B4A;'>ALASIL POS — التقارير "
                f"<span style='font-size:12px;color:#718096;'>{time.strftime('%Y-%m-%d %H:%M')}</span></h2>"
                f"<p>{summary}</p>"
                + "".join(sec_html(title, tbl) for title, tbl in self._report_bundles())
                + "</div>"
            )
            doc = QTextDocument()
            doc.setHtml(html)
            pr = QPrinter(QPrinter.HighResolution)
            pr.setOutputFormat(QPrinter.PdfFormat)
            pr.setOutputFileName(path)
            doc.print_(pr)
            self.statusBar().showMessage(f"تم حفظ ملف PDF: {path}", 8000)
        except Exception as e:
            QMessageBox.warning(self, "تصدير PDF", f"تعذّر التصدير:\n{e}")

    # ==================================================================
    # صفحة تذكيرات الديون عبر WhatsApp (لوحة تحكم المدير)
    # ==================================================================
    def build_reminders_page(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(10)
        head = QHBoxLayout()
        title = QLabel("تذكيرات الديون")
        title.setObjectName("pageTitle")
        head.addWidget(title)
        head.addStretch()
        add_btn = QPushButton("➕  دين جديد + تذكير")
        add_btn.setStyleSheet(
            "background:#1769E8;color:#ffffff;border:none;border-radius:10px;"
            "padding:8px 16px;font-weight:700;")
        add_btn.clicked.connect(self.add_reminder_dialog)
        ref_btn = QPushButton("🔄  تحديث")
        ref_btn.setStyleSheet(
            "background:#ffffff;color:#142B4A;border:1px solid #E3EAF4;"
            "border-radius:10px;padding:8px 16px;font-weight:700;")
        ref_btn.clicked.connect(self.reload_reminders)
        head.addWidget(add_btn)
        head.addWidget(ref_btn)
        lay.addLayout(head)
        sub = QLabel(
            "التذكير يفتح محادثة واتساب بالرسالة الجاهزة — الإرسال النهائي بيد المدير "
            "داخل واتساب (لا إرسال تلقائي).")
        sub.setStyleSheet("color:#718096;font-size:13px;")
        lay.addWidget(sub)
        self.rem_summary = QLabel("")
        self.rem_summary.setStyleSheet(
            "background:#0E1729;border:1px solid rgba(255,255,255,0.08);"
            "border-radius:8px;padding:8px 12px;color:#E9F1FE;font-weight:700;")
        lay.addWidget(self.rem_summary)
        self.rem_table = QTableWidget(0, 9)
        self.rem_table.setHorizontalHeaderLabels(
            ["العميل", "الهاتف", "المتبقي", "الاستحقاق", "موعد التذكير",
             "الحالة", "🟢 واتساب", "تأجيل", "إيقاف"])
        rh = self.rem_table.horizontalHeader()
        rh.setSectionResizeMode(QHeaderView.ResizeToContents)
        rh.setSectionResizeMode(0, QHeaderView.Stretch)
        self.rem_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.rem_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.rem_table.itemSelectionChanged.connect(self.load_reminder_log)
        lay.addWidget(self.rem_table, 3)
        lay.addWidget(QLabel("📋 سجل التذكيرات السابقة (للتذكير المحدد)"))
        self.rem_log_table = QTableWidget(0, 3)
        self.rem_log_table.setHorizontalHeaderLabels(["التاريخ", "الإجراء", "التفاصيل"])
        self.rem_log_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.rem_log_table.setEditTriggers(QTableWidget.NoEditTriggers)
        lay.addWidget(self.rem_log_table, 1)
        self._rem_ids = {}
        self.reload_reminders()
        return w

    def reload_reminders(self):
        if not hasattr(self, "rem_table"):
            return
        rows = db.list_debt_reminders()
        today = datetime.now().strftime("%Y-%m-%d")
        self._rem_ids = {}
        self.rem_table.setRowCount(len(rows))
        due_n = over_n = 0
        total = 0.0

        def cell(txt, color=None):
            it = QTableWidgetItem(str(txt))
            if color:
                it.setForeground(QColor(color))
            return it

        for i, r in enumerate(rows):
            rid = int(r["id"])
            self._rem_ids[i] = rid
            rem = float(r["remaining"] or 0)
            enabled = int(r.get("enabled") or 0)
            due = str(r["due_date"] or "")
            rd = str(r["remind_date"] or "")
            st = str(r.get("status") or "")
            opted = int(r.get("opt_out") or 0)
            overdue = bool(enabled) and rem > 0.009 and due < today
            due_now = bool(enabled) and rem > 0.009 and rd <= today
            if rem > 0.009:
                total += rem
                if overdue:
                    over_n += 1
                elif due_now:
                    due_n += 1
            self.rem_table.setItem(i, 0, cell(r.get("cust_name") or ""))
            self.rem_table.setItem(i, 1, cell(r.get("cust_phone") or "—"))
            self.rem_table.setItem(
                i, 2, cell(f"{rem:,.2f}",
                           "#DC4545" if overdue else ("#E9A23B" if due_now else "#E9F1FE")))
            self.rem_table.setItem(
                i, 3, cell(due + ("  ⏰" if overdue else ""),
                           "#DC4545" if overdue else None))
            self.rem_table.setItem(
                i, 4, cell(rd + ("  📌" if due_now and not overdue else ""),
                           "#E9A23B" if due_now else None))
            if rem <= 0.009:
                s_txt, s_col = "✅ مسدد", "#16A36A"
            elif not enabled:
                s_txt, s_col = ("⛔ لا رسائل (رغبة العميل)" if opted else "⏸ موقوف"), "#1769E8"
            elif st == "sent":
                s_txt, s_col = "🟢 أُرسلت", "#16A36A"
            elif st == "postponed":
                s_txt, s_col = "🗓 مؤجل", "#3B82F6"
            elif overdue:
                s_txt, s_col = "⏰ متأخر", "#DC4545"
            elif due_now:
                s_txt, s_col = "📌 حان الموعد", "#E9A23B"
            elif st == "notified":
                s_txt, s_col = "🔔 مُشعَر", "#1769E8"
            else:
                s_txt, s_col = "مجدول", "#1769E8"
            self.rem_table.setItem(i, 5, cell(s_txt, s_col))

            wa_btn = QPushButton("🟢  واتساب")
            wa_btn.setStyleSheet(
                "background:#16A36A;color:white;border:none;border-radius:8px;"
                "padding:6px 10px;font-weight:800;")
            wa_btn.setEnabled(bool(enabled) and rem > 0.009)
            wa_btn.clicked.connect(lambda _=False, x=rid: self.send_reminder_wa(x))
            self.rem_table.setCellWidget(i, 6, wa_btn)

            post_btn = QPushButton("🗓 تأجيل")
            post_btn.setStyleSheet(
                "background:#E9A23B;color:#142B4A;border:none;border-radius:8px;"
                "padding:6px 10px;font-weight:800;")
            post_btn.setEnabled(bool(enabled) and rem > 0.009)
            post_btn.clicked.connect(lambda _=False, x=rid: self.postpone_reminder(x))
            self.rem_table.setCellWidget(i, 7, post_btn)

            stop_btn = QPushButton("⛔ إيقاف")
            stop_btn.setStyleSheet(
                "background:#DC4545;color:white;border:none;border-radius:8px;"
                "padding:6px 10px;font-weight:800;")
            stop_btn.setEnabled(bool(enabled))
            stop_btn.clicked.connect(lambda _=False, x=rid: self.stop_reminder(x))
            self.rem_table.setCellWidget(i, 8, stop_btn)

        self.rem_summary.setText(
            f"⏰ متأخرة: {over_n}    ·    📌 حان موعد التذكير: {due_n}    ·    "
            f"💰 إجمالي المتبقي: {total:,.2f} د.ج    ·    عدد التذكيرات: {len(rows)}")
        if self.rem_table.currentRow() >= 0:
            self.load_reminder_log()

    def load_reminder_log(self):
        row = self.rem_table.currentRow()
        rid = self._rem_ids.get(row)
        if not rid:
            self.rem_log_table.setRowCount(0)
            return
        logs = db.get_reminder_log(rid)
        names = {
            "created": "إنشاء تذكير", "auto_credit": "بيع آجل (تلقائي)",
            "notified": "إشعار المدير", "sent": "إرسال مؤكد",
            "opened": "فتح المحادثة", "postponed": "تأجيل",
            "stopped": "إيقاف", "paid_auto": "تسديد كامل",
        }
        self.rem_log_table.setRowCount(len(logs))
        for i, lg in enumerate(logs):
            self.rem_log_table.setItem(i, 0, QTableWidgetItem(str(lg["created_at"] or "")))
            self.rem_log_table.setItem(
                i, 1, QTableWidgetItem(names.get(lg["action"], lg["action"])))
            self.rem_log_table.setItem(i, 2, QTableWidgetItem(str(lg["detail"] or "")))

    def add_reminder_dialog(self):
        """تسجيل دين جديد + تذكير: الاسم/الهاتف/المبلغ تلقائياً + تاريخا استحقاق وتذكير."""
        customers = db.list_customers("")
        debtors = [c for c in customers if float(c.get("debt") or 0) > 0]
        pool = debtors or customers
        if not pool:
            QMessageBox.warning(self, "تذكيرات الديون",
                                "لا يوجد عملاء بعد — أنشئ بطاقة عميل أولاً.")
            return
        d = QDialog(self)
        d.setWindowTitle("دين جديد + تذكير واتساب")
        d.resize(470, 360)
        f = QFormLayout(d)
        combo = QComboBox()
        for c in pool:
            ph = c.get("phone") or "بدون هاتف"
            combo.addItem(f"{c.get('name')} — {ph}", c)
        f.addRow("العميل:", combo)
        phone_lbl = QLabel("")
        phone_lbl.setStyleSheet("color:#142B4A;font-weight:700;")
        f.addRow("الهاتف (تلقائي):", phone_lbl)
        amount = QDoubleSpinBox()
        amount.setRange(0, 1e12)
        amount.setDecimals(2)
        amount.setSuffix(" د.ج")
        f.addRow("المبلغ:", amount)
        due = QDateEdit()
        due.setCalendarPopup(True)
        due.setDisplayFormat("yyyy-MM-dd")
        due.setDate(QDate.currentDate().addDays(7))
        f.addRow("تاريخ الاستحقاق:", due)
        remind = QDateEdit()
        remind.setCalendarPopup(True)
        remind.setDisplayFormat("yyyy-MM-dd")
        remind.setDate(due.date())
        f.addRow("موعد التذكير (قابل للتعديل):", remind)
        wa_box = QCheckBox("تفعيل التذكير عبر WhatsApp ✅")
        wa_box.setChecked(True)
        f.addRow("", wa_box)
        new_debt_box = QCheckBox("تسجيل المبلغ كدين جديد في حساب العميل")
        new_debt_box.setChecked(False)
        f.addRow("", new_debt_box)
        hint = QLabel("يُحترم رغبة العميل: إن كان موقوفاً عن التلقي يُنشأ التذكير موقوفاً.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#718096;font-size:12px;")
        f.addRow(hint)

        def sync():
            c = combo.currentData() or {}
            phone_lbl.setText(str(c.get("phone") or "— (لا يوجد رقم)"))
            amount.setValue(float(c.get("debt") or 0))

        combo.currentIndexChanged.connect(sync)
        sync()
        btns = QHBoxLayout()
        btns.addStretch()
        ok = QPushButton("حفظ التذكير")
        ok.setStyleSheet(
            "background:#16A36A;color:white;border:none;border-radius:10px;"
            "padding:10px 24px;font-weight:800;")
        cancel = QPushButton("إلغاء")
        cancel.clicked.connect(d.reject)
        btns.addWidget(ok)
        btns.addWidget(cancel)
        f.addRow(btns)

        def save():
            c = combo.currentData() or {}
            cid = int(c["id"])
            amt = float(amount.value())
            if amt <= 0 and not new_debt_box.isChecked():
                QMessageBox.warning(d, "تذكيرات", "أدخل مبلغاً أكبر من صفر.")
                return
            try:
                if new_debt_box.isChecked() and amt > 0:
                    db.add_debt(cid, amt, "دين يدوي (صفحة تذكيرات)")
                if wa_box.isChecked():
                    db.add_debt_reminder(
                        cid, amt, due.date().toString("yyyy-MM-dd"),
                        remind_date=remind.date().toString("yyyy-MM-dd"),
                        note="تسجيل يدوي")
            except Exception as e:
                QMessageBox.warning(d, "تذكيرات", f"تعذّر الحفظ:\n{e}")
                return
            d.accept()
            self.reload_reminders()
            self.statusBar().showMessage("🟢 حُفظ التذكير", 5000)

        ok.clicked.connect(save)
        d.exec()

    def send_reminder_wa(self, rid):
        """فتح محادثة واتساب بالرسالة الجاهزة — ثم سؤال المدير هل أرسلها فعلاً."""
        rem = db.get_debt_reminder(rid)
        if not rem:
            return
        remaining = float(rem["remaining"] or 0)
        if remaining <= 0.009:
            db.settle_paid_reminders()
            self.reload_reminders()
            QMessageBox.information(self, "تذكيرات الديون",
                                    "الدين مسدد بالكامل — أُوقف التذكير تلقائياً.")
            return
        phone = rem.get("cust_phone") or ""
        if not wa.valid_phone(phone):
            QMessageBox.warning(
                self, "رقم غير صالح",
                f"رقم هاتف العميل لا يمكن تحويله إلى صيغة +213:\n{phone!r}\n"
                "صحّح الرقم من بطاقة العميل ثم أعد المحاولة.")
            return
        store = db.get_setting("store_name") or "ALASIL POS"
        msg = wa.reminder_message(
            rem.get("cust_name") or "", remaining, rem.get("due_date") or "", store)
        link = wa.wa_link(phone, msg)
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        QDesktopServices.openUrl(QUrl(link))
        r = QMessageBox.question(
            self, "تأكيد الإرسال",
            "تم فتح محادثة واتساب بالرسالة الجاهزة.\n\n"
            "هل أرسلت الرسالة فعلاً للعميل؟\n"
            "(نعم = نُسجّل «أُرسلت» — التطبيق لا يرسل أي رسالة بنفسه)",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r == QMessageBox.Yes:
            db.mark_reminder_sent(rid)
        else:
            db.log_reminder_opened(rid)
        self.reload_reminders()

    def postpone_reminder(self, rid):
        rem = db.get_debt_reminder(rid)
        if not rem:
            return
        d = QDialog(self)
        d.setWindowTitle("تأجيل التذكير")
        v = QVBoxLayout(d)
        info = QLabel(
            f"العميل: {rem.get('cust_name')}\n"
            f"الموعد الحالي: {rem.get('remind_date')} — الاستحقاق: {rem.get('due_date')}")
        info.setStyleSheet("color:#E9F1FE;")
        v.addWidget(info)
        v.addWidget(QLabel("موعد التذكير الجديد:"))
        ed = QDateEdit()
        ed.setCalendarPopup(True)
        ed.setDisplayFormat("yyyy-MM-dd")
        ed.setDate(QDate.currentDate().addDays(3))
        v.addWidget(ed)
        row = QHBoxLayout()
        row.addStretch()
        ok = QPushButton("🗓  تأجيل")
        ok.setStyleSheet(
            "background:#E9A23B;color:#142B4A;border:none;border-radius:8px;"
            "padding:9px 22px;font-weight:800;")
        cancel = QPushButton("إلغاء")
        cancel.clicked.connect(d.reject)
        row.addWidget(ok)
        row.addWidget(cancel)
        v.addLayout(row)

        def go():
            db.postpone_debt_reminder(rid, ed.date().toString("yyyy-MM-dd"))
            d.accept()
            self.reload_reminders()
            self.statusBar().showMessage("🗓 أُجّل التذكير", 5000)

        ok.clicked.connect(go)
        d.exec()

    def stop_reminder(self, rid):
        r = QMessageBox.question(
            self, "إيقاف التذكير",
            "إيقاف التذكير لهذا العميل نهائياً؟\n"
            "(لن يُنشأ أي تذكير واتساب مستقبلاً له — رغبة العميل محفوظة)",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if r == QMessageBox.Yes:
            db.stop_debt_reminder(rid, opt_out=True)
            self.reload_reminders()
            self.statusBar().showMessage("⛔ أُوقف التذكير", 5000)

    def _check_debt_reminders(self):
        """فحص الديون المستحقة عند التشغيل — إشعار مرة واحدة يومياً (بلا تكرار)."""
        if getattr(self, "_suppress_rem_check", False):
            return
        try:
            db.settle_paid_reminders()
            due = db.due_debt_reminders()
            if not due:
                return
            db.mark_reminders_notified([int(r["id"]) for r in due])
            today = datetime.now().strftime("%Y-%m-%d")
            lines = []
            for r in due[:6]:
                rem = float(r["remaining"] or 0)
                late = str(r["due_date"] or "") < today
                mark = "⏰ متأخر" if late else "📌 حان الموعد"
                lines.append(
                    f"{mark} | {r.get('cust_name')} — {rem:,.2f} د.ج "
                    f"— استحقاق {r.get('due_date')}")
            more = f"\n… و{len(due) - 6} تذكيرات أخرى" if len(due) > 6 else ""
            self.statusBar().showMessage(
                f"🟢 {len(due)} تذكير دين حان موعده — صفحة «تذكيرات الديون»", 20000)
            dlg = QDialog(self)
            dlg.setWindowTitle("تذكيرات الديون المستحقة")
            dlg.setModal(False)
            v = QVBoxLayout(dlg)
            t = QLabel("🟢  ديون حان موعد تذكيرها اليوم")
            t.setStyleSheet("font-weight:900;font-size:16px;color:#16A36A;")
            v.addWidget(t)
            body = QLabel("\n".join(lines) + more)
            body.setWordWrap(True)
            body.setStyleSheet("color:#E9F1FE;font-size:14px;")
            v.addWidget(body)
            hint = QLabel(
                "افتح صفحة «تذكيرات الديون» للإرسال عبر واتساب أو التأجيل.\n"
                "يُمنع تكرار هذا الإشعار لنفس التذكير خلال اليوم.")
            hint.setStyleSheet("color:#718096;font-size:12px;")
            v.addWidget(hint)
            ok = QPushButton("فهمت")
            ok.setStyleSheet(
                "background:#16A36A;color:white;border:none;border-radius:8px;"
                "padding:8px 26px;font-weight:800;")
            ok.clicked.connect(dlg.close)
            v.addWidget(ok, 0, Qt.AlignCenter)
            dlg.resize(500, 230)
            dlg.show()
            QTimer.singleShot(15000, dlg.close)
        except Exception:
            pass

    def _settings_group(self, title, accent="#1769E8"):
        g = QGroupBox(title)
        g.setStyleSheet(
            "QGroupBox{background:#ffffff;border:1px solid #E3EAF4;border-radius:14px;margin-top:18px;"
            "padding:18px 14px 14px 14px;font-weight:800;color:#142B4A;}"
            "QGroupBox::title{subcontrol-origin: margin; subcontrol-position: top right; padding: 0 10px; color:" + accent + ";}"
        )
        return g

    def build_settings_page(self):
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(16, 12, 16, 14)
        outer.setSpacing(12)

        is_admin = bool(
            self.user
            and (
                self.user.get("role") == "admin"
                or self.user.get("username") == "admin"
            )
        )

        # ===== ترويسة زرقاء كما في الصورة المرجعية =====
        head = QFrame()
        head.setObjectName("setHeader")
        hl = QHBoxLayout(head)
        hl.setContentsMargins(18, 8, 18, 8)
        hl.setSpacing(12)
        hico = QLabel("\U0001f6e0\ufe0f")
        hico.setObjectName("setHeaderIcon")
        hl.addWidget(hico)
        hcol = QVBoxLayout()
        hcol.setSpacing(2)
        htitle = QLabel("الإعدادات العامة")
        htitle.setObjectName("setHeaderTitle")
        hsub = QLabel("إعدادات البرنامج وتهيئته حسب احتياجاتك")
        hsub.setObjectName("setHeaderSub")
        hcol.addWidget(htitle)
        hcol.addWidget(hsub)
        hl.addLayout(hcol)
        hl.addStretch()
        deco = QLabel("\u2699")
        deco.setObjectName("setHeaderDeco")
        hl.addWidget(deco)
        outer.addWidget(head)

        # ===== صف التبويبات كما في الصورة =====
        tabs_row = QHBoxLayout()
        tabs_row.setSpacing(8)
        self.set_tabs = []
        tab_defs = [
            ("\u2699  عام", 0, True),
            ("\U0001f9fe  الفواتير", 1, True),
            ("%  الفوائد", 2, True),
            ("\U0001f4e6  المخزون", 3, True),
            ("\U0001f465  المستخدمون", 4, is_admin),
            ("\u2601  الاتصال", 5, True),
            ("\U0001f4b3 جهاز الدفع الإلكتروني", 6, True),
        ]
        for label, idx, show in tab_defs:
            if not show:
                continue
            tb = QPushButton(label)
            tb.setObjectName("setTab")
            tb.setCheckable(True)
            tb.setCursor(Qt.PointingHandCursor)
            tb.clicked.connect(lambda _=False, i=idx: self._switch_settings_tab(i))
            tabs_row.addWidget(tb)
            self.set_tabs.append((tb, idx))
        tabs_row.addStretch()
        outer.addLayout(tabs_row)

        # ===== محتوى التبويبات =====
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.set_stack = QStackedWidget()

        # --- التبويب0: عام (متجر + قاعدة بيانات + مظهر + أمان) ---
        gen = QWidget()
        grid = QGridLayout(gen)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(12)

        g1 = self._settings_group("\U0001f3ea معلومات المتجر")
        f1 = QFormLayout(g1)
        self.set_store = QLineEdit()
        self.set_phone = QLineEdit()
        self.set_city = QLineEdit()
        self.set_tax = QDoubleSpinBox(); self.set_tax.setRange(0, 50); self.set_tax.setSuffix(" %")
        f1.addRow("اسم المتجر", self.set_store)
        f1.addRow("الهاتف", self.set_phone)
        f1.addRow("المدينة", self.set_city)
        f1.addRow("نسبة الضريبة", self.set_tax)
        grid.addWidget(g1, 0, 0)

        if is_admin:
            g_bt = self._settings_group("\U0001f5c4 معلومات قاعدة البيانات — تغيير قاعدة البيانات")
            vbt = QVBoxLayout(g_bt)
            bt_hint = QLabel(
                "اضغط «تحميل قاعدة البيانات» لعرض محتوى ملف top data واختيار "
                "النشاط (مواد غذائية، خرداوات، ملابس…) — تُستبدل قائمة التصنيفات "
                "بقائمة النشاط المختار. تُؤخذ نسخة احتياطية تلقائية قبل التغيير، "
                "وفي وضع العرض التجريبي تُمسح بيانات العرض التجريبي أولاً."
            )
            bt_hint.setWordWrap(True)
            bt_hint.setStyleSheet("color:#718096;")
            vbt.addWidget(bt_hint)
            bt_row = QHBoxLayout()
            self.bt_current = QLabel()
            self.bt_current.setStyleSheet("color:#1769E8;font-weight:700;")
            bt_row.addWidget(self.bt_current)
            bt_row.addStretch()
            vbt.addLayout(bt_row)
            bt_load = QPushButton("\u2b07  تحميل قاعدة البيانات")
            bt_load.setObjectName("loadDbBtn")
            bt_load.setStyleSheet(
                "background:#E9A23B;color:#142B4A;border:none;"
                "border-radius:10px;padding:10px 18px;font-weight:800;"
            )
            bt_load.clicked.connect(self.open_load_db_dialog)
            vbt.addWidget(bt_load)
            grid.addWidget(g_bt, 0, 1)
            self._refresh_bt_label()

        g3 = self._settings_group("\U0001f3a8 المظهر وحجم الخط")
        v3 = QVBoxLayout(g3)
        rowf = QHBoxLayout()
        self.font_slider = QSlider(Qt.Horizontal)
        self.font_slider.setRange(15, 26)
        self.font_slider.setValue(int(db.get_setting("font_size", "16") or 16))
        self.font_slider.setTickPosition(QSlider.TicksBelow)
        self.font_slider.setTickInterval(1)
        self.font_val = QLabel(str(self.font_slider.value()))
        self.font_val.setMinimumWidth(36)
        self.font_slider.valueChanged.connect(self.on_font_slide)
        rowf.addWidget(QLabel("صغير"))
        rowf.addWidget(self.font_slider, 1)
        rowf.addWidget(QLabel("كبير"))
        rowf.addWidget(self.font_val)
        v3.addLayout(rowf)
        self.font_preview = QLabel("معاينة: حجم الخط — ALASIL POS  مرحباً")
        self.font_preview.setStyleSheet("background:#F3F6FC;border:1px solid #E3EAF4;border-radius:8px;padding:14px;color:#142B4A;")
        v3.addWidget(self.font_preview)
        grid.addWidget(g3, 1, 0)

        g_sec = self._settings_group("\U0001f6e1 الأمان والصلاحيات")
        vsec = QVBoxLayout(g_sec)
        pin_row = QHBoxLayout()
        self.new_pin = QLineEdit(); self.new_pin.setEchoMode(QLineEdit.Password); self.new_pin.setPlaceholderText("كلمة سر جديدة")
        pinb = QPushButton("تغيير كلمة المرور")
        pinb.clicked.connect(self.change_pin)
        pin_row.addWidget(self.new_pin); pin_row.addWidget(pinb)
        vsec.addLayout(pin_row)
        if is_admin:
            pw_hint2 = QLabel("تُحفظ كلمات المرور مشفّرة — لا يمكن استرجاعها، فقط تغييرها من تبويب «المستخدمون».")
            pw_hint2.setWordWrap(True)
            pw_hint2.setStyleSheet("color:#718096;")
            vsec.addWidget(pw_hint2)
        # الأمان: أسفل قاعدة البيانات (مدير) أو أسفل المتجر (موظف)
        grid.addWidget(g_sec, 1 if is_admin else 0, 1)

        if is_admin and db.is_demo_mode():
            self.clear_demo_group = self._settings_group("\U0001f5d1 مسح بيانات العرض التجريبي")
            demo_layout = QVBoxLayout(self.clear_demo_group)
            demo_info = QLabel(
                "تحذير: مسح بيانات العرض التجريبي يحذف كل المنتجات والفواتير والعملاء "
                "المضافة أثناء العرض التجريبي. لا يمكن التراجع بعد التنفيذ، وستؤخذ نسخة "
                "احتياطية تلقائية قبل الحذف."
            )
            demo_info.setWordWrap(True)
            demo_info.setStyleSheet("color:#DC4545;")
            demo_layout.addWidget(demo_info)
            self.clear_demo_button = QPushButton("مسح بيانات العرض التجريبي نهائياً")
            self.clear_demo_button.setStyleSheet(
                "background:#DC4545;color:white;border:none;"
                "border-radius:10px;padding:12px;font-weight:800;"
            )
            self.clear_demo_button.clicked.connect(self.clear_demo_data)
            demo_layout.addWidget(self.clear_demo_button)
            grid.addWidget(self.clear_demo_group, 2, 0, 1, 2)

        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.set_stack.addWidget(gen)

        # --- التبويب1: الفواتير المعلّقة ---
        page_inv = QWidget()
        lv = QVBoxLayout(page_inv)
        lv.setContentsMargins(0, 0, 0, 0)
        g6 = self._settings_group("\U0001f9fe الفواتير المعلّقة")
        v6 = QVBoxLayout(g6)
        self.hold_table = QTableWidget(0, 3)
        self.hold_table.setHorizontalHeaderLabels(["#", "الوقت", "استعادة"])
        self.hold_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.hold_table.setMinimumHeight(160)
        v6.addWidget(self.hold_table)
        lv.addWidget(g6)
        lv.addStretch()
        self.set_stack.addWidget(page_inv)

        # --- التبويب2: الفوائد (الترخيص والتفعيل) ---
        page_lic = QWidget()
        ll2 = QVBoxLayout(page_lic)
        ll2.setContentsMargins(0, 0, 0, 0)
        g_lic = self._settings_group("\U0001f510 الحساب والترخيص")
        v5 = QVBoxLayout(g_lic)
        self.lic_lbl = QLabel()
        self.lic_lbl.setWordWrap(True)
        self.lic_lbl.setStyleSheet("background:#F3F6FC;border:1px solid #E3EAF4;border-radius:8px;padding:14px;color:#142B4A;")
        v5.addWidget(self.lic_lbl)
        self.req_act_btn = QPushButton("\U0001f4e9 طلب تفعيل البرنامج")
        self.req_act_btn.setStyleSheet(
            "background:#E9A23B;color:#142B4A;font-weight:bold;"
            "border:none;border-radius:8px;padding:10px 18px;"
        )
        self.req_act_btn.clicked.connect(self.open_activation_request)
        v5.addWidget(self.req_act_btn)
        if is_admin:
            act_hint = QLabel(
                "التفعيل الدائم: أدخل رمز التفعيل AL2 الموقَّع الذي وصلك من "
                "البائع (صيغة AL2.<payload>.<signature> — توقيع Ed25519 "
                "تحقق منه محلياً؛ المفتاح الخاص لا يُوزَّع مع النسخة)."
            )
            act_hint.setWordWrap(True)
            act_hint.setStyleSheet("color:#718096;")
            v5.addWidget(act_hint)
            act_row = QHBoxLayout()
            self.act_code = QLineEdit()
            self.act_code.setPlaceholderText("AL2.<payload>.<signature>")
            act_btn = QPushButton("تفعيل دائمة")
            act_btn.setStyleSheet(
                "background:#16A36A;color:white;font-weight:bold;"
                "border:none;border-radius:8px;padding:10px 18px;"
            )
            act_btn.clicked.connect(self.activate_from_settings)
            act_row.addWidget(self.act_code, 1)
            act_row.addWidget(act_btn)
            v5.addLayout(act_row)
        else:
            self.act_code = QLineEdit()
            self.act_code.hide()
        ll2.addWidget(g_lic)
        ll2.addStretch()
        self.set_stack.addWidget(page_lic)

        # --- التبويب3: المخزون (وحدات القياس) ---
        page_stock = QWidget()
        vs = QVBoxLayout(page_stock)
        vs.setContentsMargins(0, 0, 0, 0)
        g4 = self._settings_group("\U0001f4cf وحدات القياس")
        v4 = QVBoxLayout(g4)
        self.unit_table = QTableWidget(0, 4)
        self.unit_table.setHorizontalHeaderLabels(["العربية", "Français", "كسور؟", "حذف"])
        self.unit_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.unit_table.setMinimumHeight(180)
        v4.addWidget(self.unit_table)
        urow = QHBoxLayout()
        self.new_unit_ar = QLineEdit(); self.new_unit_ar.setPlaceholderText("وحدة جديدة مثلاً: دزينة")
        self.new_unit_fr = QLineEdit(); self.new_unit_fr.setPlaceholderText("FR")
        self.new_unit_dec = QComboBox(); self.new_unit_dec.addItems(["عدد صحيح", "كسور (وزن/طول)"])
        ub = QPushButton("إضافة وحدة")
        ub.clicked.connect(self.add_unit)
        urow.addWidget(self.new_unit_ar); urow.addWidget(self.new_unit_fr); urow.addWidget(self.new_unit_dec); urow.addWidget(ub)
        v4.addLayout(urow)
        vs.addWidget(g4)
        vs.addStretch()
        self.set_stack.addWidget(page_stock)

        # --- التبويب4: المستخدمون (كلمات المرور) ---
        page_users = QWidget()
        if is_admin:
            vp = QVBoxLayout(page_users)
            vp.setContentsMargins(0, 0, 0, 0)
            g_pw = self._settings_group("\U0001f511 كلمات مرور الحسابات")
            vpw = QVBoxLayout(g_pw)
            pw_hint = QLabel(
                "اختر الحساب واكتب كلمة السر الجديدة (8 أحرف على الأقل). "
                "تُحفظ مشفّرة — لا يمكن استرجاعها، فقط تغييرها من هنا."
            )
            pw_hint.setWordWrap(True)
            pw_hint.setStyleSheet("color:#718096;")
            vpw.addWidget(pw_hint)
            self.pw_rows_box = QVBoxLayout()
            vpw.addLayout(self.pw_rows_box)
            vp.addWidget(g_pw)
            vp.addStretch()
            self._rebuild_password_rows()
        self.set_stack.addWidget(page_users)

        # --- التبويب5: الاتصال (شبكة) ---
        page_net = QWidget()
        ln = QVBoxLayout(page_net)
        ln.setContentsMargins(0, 0, 0, 0)
        g2 = self._settings_group("\U0001f310 الاتصال (شبكة جهازين)")
        f2 = QFormLayout(g2)
        self.net_mode = QComboBox()
        self.net_mode.addItems(["مستقل (جهاز واحد)", "خادم (يستقبل الجهاز الآخر)", "عميل (يتصل بالخادم)"])
        self.net_host = QLineEdit()
        self.net_host.setPlaceholderText("IP الخادم مثل 192.168.1.20")
        self.net_port = QSpinBox(); self.net_port.setRange(1024, 65535); self.net_port.setValue(9876)
        self.net_pw = QLineEdit(); self.net_pw.setEchoMode(QLineEdit.Password)
        self.net_pw.setPlaceholderText("كلمة سر الشبكة بين الجهازين")
        f2.addRow("الوضع", self.net_mode)
        f2.addRow("عنوان الخادم", self.net_host)
        f2.addRow("المنفذ", self.net_port)
        f2.addRow("كلمة سر الشبكة", self.net_pw)
        ln.addWidget(g2)
        ln.addStretch()
        self.set_stack.addWidget(page_net)

        # --- التبويب6: جهاز الدفع الإلكتروني TPE (المرحلة3B) ---
        # قراءة/حفظ ملف إعدادات فقط — **لا اتصال ولا استدعاء جهاز عند الفتح**
        page_tpe = QWidget()
        vtpe = QVBoxLayout(page_tpe)
        vtpe.setContentsMargins(0, 0, 0, 0)
        vtpe.setSpacing(12)
        self.tpe_group = self._settings_group(
            "\U0001f4b3 جهاز الدفع الإلكتروني (TPE)")
        vg = QVBoxLayout(self.tpe_group)
        vg.setSpacing(10)
        self.tpe_hint = QLabel(
            "اختر المحول ووسيلة الاتصال — تُحفظ الإعدادات في ملف منفصل "
            "ولا يُنشأ أي اتصال عند فتح هذه الصفحة.\n"
            "Choisissez le terminal et le moyen de connexion — aucun "
            "établissement de connexion à l'ouverture de cette page.")
        self.tpe_hint.setWordWrap(True)
        self.tpe_hint.setStyleSheet("color:#718096;font-weight:400;")
        vg.addWidget(self.tpe_hint)

        tpe_form = QFormLayout()
        tpe_form.setSpacing(10)
        self.tpe_l_enabled = QLabel()
        self.tpe_enabled = QCheckBox()
        self.tpe_l_adapter = QLabel()
        self.tpe_adapter = QComboBox()
        self.tpe_adapter.setModel(QStandardItemModel())
        self.tpe_l_transport = QLabel()
        self.tpe_transport = QComboBox()
        self.tpe_transport.addItem("TCP/IP", "tcp")
        self.tpe_transport.addItem("Serial / USB", "serial")
        self.tpe_l_host = QLabel()
        self.tpe_host = QLineEdit()
        self.tpe_host.setPlaceholderText("192.168.1.10")
        self.tpe_l_port = QLabel()
        self.tpe_port = QSpinBox()
        self.tpe_port.setRange(0, 65535)
        self.tpe_port.setSpecialValueText("0 — غير محدد / non défini")
        self.tpe_l_serial = QLabel()
        self.tpe_serial = QLineEdit()
        self.tpe_serial.setPlaceholderText("/dev/ttyUSB0 · COM3")
        self.tpe_l_baud = QLabel()
        self.tpe_baud = QSpinBox()
        self.tpe_baud.setRange(1, 10_000_000)
        self.tpe_baud.setValue(9600)
        self.tpe_l_timeout = QLabel()
        self.tpe_timeout = QDoubleSpinBox()
        self.tpe_timeout.setRange(0.1, 300.0)
        self.tpe_timeout.setDecimals(1)
        self.tpe_timeout.setSuffix(" s")
        self.tpe_timeout.setValue(60.0)
        self.tpe_l_tid = QLabel()
        self.tpe_tid = QLineEdit()
        self.tpe_l_currency = QLabel()
        self.tpe_currency = QLineEdit()
        self.tpe_l_prod = QLabel()
        self.tpe_prod = QCheckBox()
        for _lab, _wid in (
            (self.tpe_l_enabled, self.tpe_enabled),
            (self.tpe_l_adapter, self.tpe_adapter),
            (self.tpe_l_transport, self.tpe_transport),
            (self.tpe_l_host, self.tpe_host),
            (self.tpe_l_port, self.tpe_port),
            (self.tpe_l_serial, self.tpe_serial),
            (self.tpe_l_baud, self.tpe_baud),
            (self.tpe_l_timeout, self.tpe_timeout),
            (self.tpe_l_tid, self.tpe_tid),
            (self.tpe_l_currency, self.tpe_currency),
            (self.tpe_l_prod, self.tpe_prod),
        ):
            _lab.setStyleSheet("font-weight:600;color:#142B4A;")
            tpe_form.addRow(_lab, _wid)
        vg.addLayout(tpe_form)

        self.tpe_status = QLabel("")
        self.tpe_status.setWordWrap(True)
        self.tpe_status.setStyleSheet("font-weight:700;")
        vg.addWidget(self.tpe_status)

        tpe_btns = QHBoxLayout()
        self.tpe_save_btn = QPushButton()
        self.tpe_save_btn.setStyleSheet(
            "background:#16A36A;color:white;border:none;border-radius:10px;"
            "padding:10px 20px;font-weight:800;")
        self.tpe_reload_btn = QPushButton()
        self.tpe_reload_btn.setStyleSheet(
            "background:#E9F1FE;color:#1769E8;border:1px solid #E3EAF4;"
            "border-radius:10px;padding:10px 16px;font-weight:700;")
        self.tpe_save_btn.clicked.connect(
            lambda _=False: self.save_tpe_settings())
        self.tpe_reload_btn.clicked.connect(
            lambda _=False: self.reload_tpe_settings())
        tpe_btns.addWidget(self.tpe_save_btn)
        tpe_btns.addWidget(self.tpe_reload_btn)
        tpe_btns.addStretch()
        vg.addLayout(tpe_btns)
        vtpe.addWidget(self.tpe_group)

        self.tpe_sec = QLabel(
            "\U0001f512  لا تُخزَّن أي بيانات بطاقة (PAN/CVV/تاريخ صلاحية) "
            "ولا كلمات مرور — إعدادات اتصال فقط.\n"
            "\U0001f512  Aucune donnée de carte (PAN/CVC) ni mot de passe "
            "n'est stocké.")
        self.tpe_sec.setWordWrap(True)
        self.tpe_sec.setStyleSheet(
            "color:#718096;background:#F3F6FC;border:1px solid #E3EAF4;"
            "border-radius:10px;padding:10px;")
        vtpe.addWidget(self.tpe_sec)
        vtpe.addStretch()

        self.tpe_store = ConfigStore(db.APP_DIR / "tpe_settings.json")
        self._tpe_fill_adapter_combo()
        self.set_stack.addWidget(page_tpe)          # التبويب6
        self._apply_tpe_texts()
        self.tpe_transport.currentIndexChanged.connect(
            lambda _=0: self._tpe_update_field_states())
        self.tpe_prod.toggled.connect(self._tpe_on_prod_toggled)
        self.reload_tpe_settings()

        scroll.setWidget(self.set_stack)
        outer.addWidget(scroll, 1)

        # ===== شريط الحفظ كما في الصورة =====
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.save_status = QLabel("\u2713  تم حفظ الإعدادات بنجاح")
        self.save_status.setObjectName("saveStatus")
        self.save_status.hide()
        foot.addWidget(self.save_status)
        foot.addStretch()
        reset_btn = QPushButton("\U0001f504  إعادة تعيين")
        reset_btn.setCursor(Qt.PointingHandCursor)
        reset_btn.clicked.connect(self._reset_settings)
        save_btn = QPushButton("\U0001f4be  حفظ التغييرات")
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.clicked.connect(self.save_settings)
        cancel_btn = QPushButton("\u2715  إلغاء")
        cancel_btn.setCursor(Qt.PointingHandCursor)
        cancel_btn.clicked.connect(self.reload_settings)
        foot.addWidget(reset_btn)
        foot.addWidget(save_btn)
        foot.addWidget(cancel_btn)
        outer.addLayout(foot)

        self._switch_settings_tab(0)
        return w

    def _switch_settings_tab(self, idx):
        if not hasattr(self, "set_stack"):
            return
        self.set_stack.setCurrentIndex(idx)
        for b, i in getattr(self, "set_tabs", []):
            b.setChecked(i == idx)

    def _reset_settings(self):
        """إعادة حقول الإعدادات إلى القيم الافتراضية (تُطبَّق عند الحفظ)."""
        self.set_store.setText("ALASIL POS")
        self.set_phone.setText("0550 00 00 00")
        self.set_city.setText("الجزائر")
        self.set_tax.setValue(19)
        try:
            self.font_slider.setValue(18)
        except Exception:
            pass
        self.net_mode.setCurrentIndex(0)
        self.net_host.clear()
        self.net_port.setValue(9876)
        self.net_pw.setText("123456")
        if hasattr(self, "save_status"):
            self.save_status.hide()
        if hasattr(self, "tpe_enabled"):
            self._tpe_apply_values(dict(PTERM_DEFAULTS))
            self._tpe_status(
                True,
                "أُعيدت حقول TPE إلى الافتراضي (تُطبَّق عند الحفظ) / "
                "Champs TPE réinitialisés (appliqué à l'enregistrement)")
        QMessageBox.information(
            self, "ALASIL",
            "أُعيدت الحقول إلى القيم الافتراضية — اضغط «حفظ التغييرات» للتأكيد.",
        )


    def clear_demo_data(self):
        is_admin = bool(
            self.user
            and (
                self.user.get("role") == "admin"
                or self.user.get("username") == "admin"
            )
        )
        if not is_admin:
            QMessageBox.warning(self, "ALASIL POS", "هذا الإجراء متاح للمدير فقط.")
            return

        if not db.is_demo_mode():
            if hasattr(self, "clear_demo_group"):
                self.clear_demo_group.hide()
            QMessageBox.information(
                self, "ALASIL POS",
                "لا توجد بيانات عرض تجريبي حالية لمسحها."
            )
            return

        answer = QMessageBox.question(
            self,
            "تأكيد مسح بيانات العرض التجريبي",
            "هل أنت متأكد من مسح بيانات العرض التجريبي نهائياً؟\n\n"
            "سيتم حذف كل سجلات العرض التجريبي من قاعدة البيانات.\n"
            "ستؤخذ نسخة احتياطية تلقائية قبل بدء الحذف.\n"
            "هل تريد المتابعة؟",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return

        try:
            admin_id = self.user.get("id")
            if admin_id is None:
                raise PermissionError("تعذر تحديد المستخدم الحالي. أعد تسجيل الدخول ثم حاول مجدداً.")

            backup_path = db.clear_demo_data(admin_id)

            if hasattr(self, "clear_demo_group"):
                self.clear_demo_group.hide()

            QMessageBox.information(
                self,
                "تم مسح بيانات العرض التجريبي",
                "تم مسح بيانات العرض التجريبي بنجاح.\n"
                "تم حفظ نسخة احتياطية قبل الحذف.\n\n"
                f"مسار النسخة:\n{backup_path}\n\n"
                "يمكنك استعادة البيانات من هذا الملف في أي وقت لاحقاً."
            )
        except Exception as exc:
            QMessageBox.critical(
                self,
                "خطأ في عملية المسح",
                f"فشلت عملية المسح.\n\n{exc}"
            )

    def _refresh_bt_label(self):
        if not hasattr(self, "bt_current"):
            return
        active = db.get_setting("active_specialty", "")
        name = next(
            (t["name_ar"] for t in getattr(self, "_bt_types", []) if t["id"] == active),
            "",
        )
        self.bt_current.setText(
            f"الاختصاص الحالي: {name}" if name else "الاختصاص الحالي: —"
        )

    def open_load_db_dialog(self):
        """زر «تحميل قاعدة البيانات»: يعرض محتوى مجلد top data — اختر النشاط
        (خرداوات، ملابس،…) ثم يُحمّل قاعدته. مع زر لفتح المجلد نفسه."""
        is_admin = bool(
            self.user
            and (
                self.user.get("role") == "admin"
                or self.user.get("username") == "admin"
            )
        )
        if not is_admin:
            QMessageBox.warning(self, "ALASIL POS", "هذا الإجراء متاح للمدير فقط.")
            return
        types = db.load_business_types()
        if not types:
            QMessageBox.warning(
                self, "ALASIL POS",
                "لا توجد اختصاصات في مجلد «top data».")
            return
        active = db.get_setting("active_specialty", "")

        dlg = QDialog(self)
        dlg.setWindowTitle("تحميل قاعدة البيانات — ملف top data")
        dlg.setMinimumWidth(580)
        v = QVBoxLayout(dlg)
        info = QLabel(
            "اختر النشاط الذي تريد تحميل قاعدته — القائمة مقروءة من مجلد "
            "«top data» (ملف مستقل لكل نشاط: مواد غذائية، خرداوات، …):")
        info.setWordWrap(True)
        info.setStyleSheet("color:#718096;")
        v.addWidget(info)
        lw = QListWidget()
        lw.setStyleSheet(
            "QListWidget{background:#FFFFFF;border:1px solid #E3EAF4;color:#142B4A;"
            "border-radius:10px;font-size:15px;}"
            "QListWidget::item{padding:10px 12px;}"
            "QListWidget::item:selected{background:#E9F1FE;color:#1769E8;}")
        v.addWidget(lw)

        def fill_list():
            lw.clear()
            select_row = -1
            for i, t in enumerate(types):
                n = len(t["categories"])
                label = f"{t['emoji']}   {t['name_ar']}   —   {n} تصنيفات"
                if t["id"] == active:
                    label += "   ✅ الحالي"
                    select_row = i
                it = QListWidgetItem(label)
                it.setData(Qt.UserRole, t["id"])
                it.setData(Qt.UserRole + 1, t["name_ar"])
                lw.addItem(it)
            if select_row >= 0:
                lw.setCurrentRow(select_row)

        fill_list()
        v.addWidget(lw)
        status = QLabel("")
        status.setStyleSheet("color:#142B4A;font-size:12px;")
        v.addWidget(status)
        row = QHBoxLayout()
        open_btn = QPushButton("📂  فتح مجلد top data")
        open_btn.setStyleSheet(
            "background:#ffffff;color:#142B4A;border:1px solid #E3EAF4;"
            "border-radius:9px;padding:8px 14px;font-weight:700;")
        ref_btn = QPushButton("🔄  تحديث القائمة")
        ref_btn.setStyleSheet(
            "background:#ffffff;color:#142B4A;border:1px solid #E3EAF4;"
            "border-radius:9px;padding:8px 14px;font-weight:700;")
        row.addWidget(open_btn)
        row.addWidget(ref_btn)
        row.addStretch()
        v.addLayout(row)

        def open_file():
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            path = db.top_data_path()
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
            status.setText(
                "فُتح المجلد — عدّل ملف النشاط ثم اضغط «تحديث القائمة».")

        def refresh_list():
            types[:] = db.load_business_types()
            fill_list()
            status.setText("حُدّثت القائمة من مجلد top data.")

        open_btn.clicked.connect(open_file)
        ref_btn.clicked.connect(refresh_list)

        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton("إلغاء")
        cancel.clicked.connect(dlg.reject)
        load = QPushButton("⬇  تحميل القاعدة المختارة")
        load.setStyleSheet(
            "background:#E9A23B;color:#142B4A;border:none;"
            "border-radius:10px;padding:11px 26px;font-weight:900;font-size:15px;")
        btns.addWidget(cancel)
        btns.addWidget(load)
        v.addLayout(btns)

        def do_load():
            it = lw.currentItem()
            if not it:
                QMessageBox.warning(dlg, "تحميل قاعدة البيانات",
                                    "اختر نشاطاً من القائمة أولاً.")
                return
            bt_id = it.data(Qt.UserRole)
            bt_name = it.data(Qt.UserRole + 1)
            dlg.accept()
            self._confirm_and_apply(bt_id, bt_name)

        load.clicked.connect(do_load)
        lw.itemDoubleClicked.connect(lambda _: do_load())
        dlg.exec()

    def _confirm_and_apply(self, bt_id, bt_name):
        demo = db.is_demo_mode()
        msg = (
            f"تطبيق الاختصاص «{bt_name}»؟\n\n"
            "• سيتم استبدال قائمة التصنيفات الحالية بقائمة الاختصاص\n"
            "• ستؤخذ نسخة احتياطية تلقائية قبل التغيير\n"
        )
        if demo:
            msg += "• وضع العرض التجريبي: ستُمسح بيانات العرض التجريبي أولاً\n"
        msg += "\nهل تريد المتابعة؟"
        answer = QMessageBox.question(
            self,
            "تغيير قاعدة البيانات",
            msg,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        try:
            admin_id = self.user.get("id")
            if admin_id is None:
                raise PermissionError(
                    "تعذر تحديد المستخدم الحالي. أعد تسجيل الدخول ثم حاول مجدداً."
                )
            stats = db.apply_business_type(bt_id, admin_id)
        except Exception as exc:
            QMessageBox.critical(
                self,
                "خطأ في تغيير قاعدة البيانات",
                f"فشلت العملية.\n\n{exc}",
            )
            return

        # refresh everything that reads categories
        self.cat_id = 1
        self.rebuild_cats()
        if hasattr(self, "cat_table"):
            self.reload_cats_table()
        self.refresh_products()
        if hasattr(self, "prod_table"):
            self.reload_products_table()
        if hasattr(self, "unit_table"):
            self.reload_units_table()
        if hasattr(self, "ws_page"):
            # (أُزيلت شرائح التصنيفات من الجملة — يكفي تحديث العدّاد)
            self.ws_page.reload()
        if stats.get("demo_cleared") and hasattr(self, "clear_demo_group"):
            self.clear_demo_group.hide()
        self._refresh_bt_label()
        extra = (
            "\nتم مسح بيانات العرض التجريبي." if stats.get("demo_cleared") else ""
        )
        QMessageBox.information(
            self,
            "ALASIL POS",
            f"تم تطبيق اختصاص «{bt_name}».{extra}\n\n"
            f"تصنيفات مضافة: {stats['added']} — محذوفة: {stats['removed']}\n"
            f"منتجات أُعيد تصنيفها: {stats['moved']}\n"
            f"مسار النسخة الاحتياطية:\n{stats['backup']}",
        )

    def on_font_slide(self, v):
        self.font_val.setText(str(v))
        self.apply_theme(v)

    # ===== إعدادات TPE (المرحلة3B) — ConfigStore فقط · بلا اتصال =====
    @staticmethod
    def _tpe_item_text(vid, ar):
        if vid == "manual":
            return ("Manual — دفع يدوي (بلا جهاز)" if ar
                    else "Manual — paiement manuel (sans terminal)")
        if vid == "simulator":
            return ("Simulator (للاختبارات فقط)" if ar
                    else "Simulator (tests seulement)")
        name = "PAX" if vid == "pax" else vid.capitalize()
        if ar:
            return f"{name} (غير متاح — وثائق رسمية مطلوبة)"
        return f"{name} (indisponible — docs officielles requises)"

    def _tpe_fill_adapter_combo(self):
        """بناء قائمة المحولات من السجل — غير المتاح يُعطَّل (لا يُفعَّل)."""
        model = QStandardItemModel()
        self._tpe_adapter_model = model   # مرجع محفوظ (setModel لا يملكه)
        for vid in ("manual", "ingenico", "verifone", "pax", "simulator"):
            try:
                info = pt_registry.get(vid)
            except Exception:
                continue
            item = QStandardItem(self._tpe_item_text(vid, True))
            item.setData(vid, Qt.UserRole)   # دور صريح (افتراضي PySide غير UserRole)
            if not info.available:
                item.setEnabled(False)
            model.appendRow(item)
        self.tpe_adapter.setModel(model)
        self.tpe_adapter.setCurrentIndex(0)

    def _tpe_sync_simulator_item(self):
        """المحاكي يُعطَّل في وضع الإنتاج — ليس جهاز دفع حقيقياً."""
        model = self.tpe_adapter.model()
        for r in range(model.rowCount()):
            it = model.item(r)
            if it.data(Qt.UserRole) == "simulator":
                try:
                    available = pt_registry.get("simulator").available
                except Exception:
                    available = False
                it.setEnabled(bool(available)
                              and not self.tpe_prod.isChecked())
                break

    def _tpe_on_prod_toggled(self, checked=False):
        self._tpe_sync_simulator_item()
        if checked and self.tpe_adapter.currentData() == "simulator":
            self._tpe_status(
                False,
                "Simulator غير متاح في وضع الإنتاج / "
                "Simulator indisponible en mode production")

    def _tpe_update_field_states(self):
        """وسيلة الاتصال تفعّل حقولها عند الحاجة فقط."""
        tcp = self.tpe_transport.currentData() != "serial"
        self.tpe_host.setEnabled(tcp)
        self.tpe_port.setEnabled(tcp)
        self.tpe_serial.setEnabled(not tcp)
        self.tpe_baud.setEnabled(not tcp)

    def _tpe_status(self, ok, msg):
        self.tpe_status.setText(msg)
        self.tpe_status.setStyleSheet(
            "color:#16A36A;font-weight:700;" if ok
            else "color:#DC4545;font-weight:700;")

    def _apply_tpe_texts(self):
        """نصوص ثنائية اللغة لقسم TPE (عند البناء وعند تغيير اللغة)."""
        if not hasattr(self, "tpe_adapter"):
            return
        ar = self.lang == "ar"
        for b, i in getattr(self, "set_tabs", []):
            if i == 6:
                b.setText("  \U0001f4b3  جهاز الدفع الإلكتروني" if ar
                          else "  \U0001f4b3  Terminal de paiement (TPE)")
        if hasattr(self, "tpe_group"):
            self.tpe_group.setTitle(
                "  \U0001f4b3  جهاز الدفع الإلكتروني (TPE)" if ar
                else "  \U0001f4b3  Terminal de paiement (TPE)")
        labels = {
            "tpe_l_enabled": ("تفعيل نظام TPE", "Activer le système TPE"),
            "tpe_l_adapter": ("نوع المحول", "Type de terminal"),
            "tpe_l_transport": ("وسيلة الاتصال", "Moyen de connexion"),
            "tpe_l_host": ("عنوان IP", "Adresse IP"),
            "tpe_l_port": ("المنفذ (Port)", "Port"),
            "tpe_l_serial": ("منفذ Serial / USB", "Port série / USB"),
            "tpe_l_baud": ("سرعة الاتصال (Baudrate)", "Débit (baudrate)"),
            "tpe_l_timeout": ("المهلة (ثانية)", "Délai (s)"),
            "tpe_l_tid": ("Terminal ID", "Terminal ID"),
            "tpe_l_currency": ("العملة", "Devise"),
            "tpe_l_prod": ("وضع الإنتاج", "Mode production"),
        }
        for attr, (a, f) in labels.items():
            lbl = getattr(self, attr, None)
            if lbl is not None:
                lbl.setText(a if ar else f)
        if hasattr(self, "tpe_hint"):
            self.tpe_hint.setText(
                "اختر المحول ووسيلة الاتصال — تُحفظ الإعدادات في ملف منفصل "
                "ولا يُنشأ أي اتصال عند فتح هذه الصفحة.\n"
                "Choisissez le terminal et le moyen de connexion — aucun "
                "établissement de connexion à l'ouverture de cette page."
                if ar else
                "Choisissez le terminal et le moyen de connexion — les "
                "réglages sont enregistrés dans un fichier séparé et aucune "
                "connexion n'est établie à l'ouverture de cette page.\n"
                "اختر المحول ووسيلة الاتصال — حفظ في ملف منفصل بلا اتصال.")
        if hasattr(self, "tpe_sec"):
            self.tpe_sec.setText(
                "\U0001f512  لا تُخزَّن أي بيانات بطاقة (PAN/CVV/تاريخ "
                "صلاحية) ولا كلمات مرور — إعدادات اتصال فقط.\n"
                "\U0001f512  Aucune donnée de carte (PAN/CVC) ni mot de "
                "passe n'est stocké.")
        if hasattr(self, "tpe_save_btn"):
            self.tpe_save_btn.setText(
                "\U0001f4be  حفظ إعدادات TPE" if ar
                else "\U0001f4be  Enregistrer (TPE)")
        if hasattr(self, "tpe_reload_btn"):
            self.tpe_reload_btn.setText(
                "↺  استعادة من الملف" if ar else "↺  Restaurer")
        model = self.tpe_adapter.model()
        for r in range(model.rowCount()):
            it = model.item(r)
            vid = it.data(Qt.UserRole)
            if vid:
                it.setText(self._tpe_item_text(vid, ar))
        self._tpe_sync_simulator_item()

    def _tpe_apply_values(self, vals, err=""):
        """ملء حقول TPE من قاموس إعدادات (ملف أو افتراضات)."""
        self.tpe_enabled.setChecked(bool(vals.get("pterm.enabled", True)))
        # وضع الإنتاج أولاً: يحدّد توفر المحاكي قبل اختيار المحول
        # (إصلاح مراجعة3B:منع عرض محول معطَّل كمُختَار من ملف يدوي)
        self.tpe_prod.setChecked(bool(vals.get("pterm.production_mode", True)))
        self._tpe_sync_simulator_item()
        adapter = vals.get("pterm.adapter", "manual")
        model = self.tpe_adapter.model()
        target, found_ok = None, False
        for r in range(model.rowCount()):
            it = model.item(r)
            if it.data(Qt.UserRole) == adapter:
                target = r
                found_ok = it.isEnabled()
                break
        if target is None or not found_ok:
            # محول غير متاح في الملف — تحذير + عرض manual (الملف لا يتغير
            # حتى يضغط المستخدم حفظ)
            if adapter != "manual":
                err = ((err + "\n") if err else "") + (
                    f"محول غير متاح في الملف: {adapter} / "
                    f"Terminal indisponible dans le fichier: {adapter}")
            for r in range(model.rowCount()):
                if model.item(r).data(Qt.UserRole) == "manual":
                    target = r
                    break
        if target is not None:
            self.tpe_adapter.setCurrentIndex(target)
        self.tpe_transport.setCurrentIndex(
            1 if vals.get("pterm.transport", "tcp") == "serial" else 0)
        self.tpe_host.setText(str(vals.get("pterm.host", "")))
        try:
            self.tpe_port.setValue(int(vals.get("pterm.port", 0)))
        except (TypeError, ValueError):
            self.tpe_port.setValue(0)
        self.tpe_serial.setText(str(vals.get("pterm.serial_port", "")))
        try:
            self.tpe_baud.setValue(int(vals.get("pterm.baudrate", 9600)))
        except (TypeError, ValueError):
            self.tpe_baud.setValue(9600)
        try:
            self.tpe_timeout.setValue(float(vals.get("pterm.timeout_s", 60)))
        except (TypeError, ValueError):
            self.tpe_timeout.setValue(60.0)
        self.tpe_tid.setText(str(vals.get("pterm.terminal_id", "")))
        self.tpe_currency.setText(str(vals.get("pterm.currency", "DZD")))
        self._tpe_update_field_states()
        self._tpe_sync_simulator_item()
        if err:
            self._tpe_status(False, err)
        else:
            self._tpe_status(True, "تمت الاستعادة / Restauré ✓")

    def reload_tpe_settings(self):
        """استعادة إعدادات TPE من الملف — قراءة فقط بلا أي اتصال."""
        if not hasattr(self, "tpe_store"):
            return
        try:
            vals = self.tpe_store.as_dict()
            err = ""
        except ConfigError as e:
            vals = dict(PTERM_DEFAULTS)
            err = str(e)
        self._tpe_apply_values(vals, err)

    def save_tpe_settings(self):
        """حفظ إعدادات TPE عبر ConfigStore — يعيد True عند النجاح.

        لا يستدعي أي جهاز أو اتصال — الكتابة في ملف tpe_settings.json فقط.
        """
        if not hasattr(self, "tpe_store"):
            return True
        values = {
            "pterm.enabled": self.tpe_enabled.isChecked(),
            "pterm.adapter": self.tpe_adapter.currentData() or "manual",
            "pterm.transport": self.tpe_transport.currentData() or "tcp",
            "pterm.host": self.tpe_host.text().strip(),
            "pterm.port": int(self.tpe_port.value()),
            "pterm.serial_port": self.tpe_serial.text().strip(),
            "pterm.baudrate": int(self.tpe_baud.value()),
            "pterm.timeout_s": float(self.tpe_timeout.value()),
            "pterm.terminal_id": self.tpe_tid.text().strip(),
            "pterm.currency": self.tpe_currency.text().strip(),
            "pterm.production_mode": self.tpe_prod.isChecked(),
        }
        #1) سياسة الواجهة: لا تفعيل محول غير متاح (السجل مصدر الحقيقة)
        vid = values["pterm.adapter"]
        try:
            info = pt_registry.get(vid)
            avail = bool(info and info.available)
        except Exception:
            avail = False
        if not avail:
            msg = (f"محول غير متاح: {vid} / Terminal indisponible: {vid}")
            self._tpe_err = msg
            self._tpe_status(False, msg)
            return False
        #2) المحاكي ليس جهازاً حقيقياً — لا يُفعَّل مع وضع الإنتاج
        if vid == "simulator" and values["pterm.production_mode"]:
            msg = ("لا يمكن تفعيل Simulator في وضع الإنتاج — ألغِ وضع "
                   "الإنتاج أو اختر Manual.\n"
                   "Simulator impossible en mode production — "
                   "désactivez-le ou choisissez Manual.")
            self._tpe_err = msg
            self._tpe_status(False, msg)
            return False
        #3) التحقق من القيم — مصدر واحد: ConfigStore (لا تكرار للقواعد هنا)
        try:
            self.tpe_store.set_many(values)
        except ConfigError as e:
            if "تالف" not in str(e):
                # خطأ تحقق عادي — الملف سليم ولا يُلمس
                self._tpe_err = str(e)
                self._tpe_status(False, str(e))
                return False
            # ملف تالف: ضغطة أولى تنبيه · ثانية يُعاد إنشاؤه
            # (لا محتوى قابل للقراءة يُفقد أصلاً)
            if not getattr(self, "_tpe_corrupt_ack", False):
                self._tpe_corrupt_ack = True
                self._tpe_err = str(e)
                self._tpe_status(
                    False, str(e) + "\nاضغط حفظ مجدداً لإعادة إنشاء الملف"
                    " / Réenregistrez pour recréer le fichier")
                return False
            try:
                Path(self.tpe_store.path).unlink(missing_ok=True)
            except OSError:
                pass
            try:
                self.tpe_store.set_many(values)
            except ConfigError as e2:
                self._tpe_err = str(e2)
                self._tpe_status(False, str(e2))
                return False
        self._tpe_corrupt_ack = False
        self._tpe_err = ""
        self._tpe_status(
            True, "تم حفظ إعدادات TPE ✓ / Réglages TPE enregistrés ✓")
        return True

    def reload_settings(self):
        self._rebuild_password_rows()
        self._refresh_bt_label()
        self.set_store.setText(db.get_setting("store_name"))
        self.set_phone.setText(db.get_setting("store_phone"))
        self.set_city.setText(db.get_setting("store_city"))
        try:
            self.set_tax.setValue(db.tax_rate() * 100)
        except Exception:
            self.set_tax.setValue(19)
        m = db.get_setting("net_mode", "local")
        self.net_mode.setCurrentIndex({"local": 0, "server": 1, "client": 2}.get(m, 0))
        self.net_host.setText(db.get_setting("net_host", ""))
        try:
            self.net_port.setValue(int(db.get_setting("net_port", "9876") or 9876))
        except ValueError:
            self.net_port.setValue(9876)
        self.net_pw.setText(db.get_setting("net_password", ""))
        self.net_pw.setPlaceholderText("8 أحرف على الأقل (إلزامي للخادم/العميل)")
        try:
            fs = int(db.get_setting("font_size", "13") or 13)
        except ValueError:
            fs = 13
        self.font_slider.blockSignals(True)
        self.font_slider.setValue(fs)
        self.font_slider.blockSignals(False)
        self.font_val.setText(str(fs))
        self.reload_holds()
        self.reload_units_table()
        st = license_mod.activation_status()
        if st["activated"]:
            self.lic_lbl.setText(
                "✅ التفعيل: دائم — البرنامج مفتوح بالكامل (بدون قيود)."
            )
        elif st["expired"]:
            self.lic_lbl.setText(
                f"⚠️ انتهت الفترة التجريبية ({license_mod.TRIAL_DAYS} يوماً) — أدخل كود التفعيل "
                "أدناه (للمدير) أو عند تسجيل الدخول."
            )
        else:
            self.lic_lbl.setText(
                f"🧪 الفترة التجريبية: {st['days_left']} من "
                f"{license_mod.TRIAL_DAYS} أيام متبقية — بدأت {st['first_run']}. "
                "البرنامج يعمل بشكل كامل بدون تفعيل حتى الانتهاء."
            )

        if hasattr(self, "reload_tpe_settings"):
            self.reload_tpe_settings()

    def activate_from_settings(self):
        ok, msg = license_mod.activate(self.act_code.text())
        try:
            db.audit_event(
                "license.activate", entity="license",
                user_id=(self.user or {}).get("id"),
                after={"machine": license_mod.machine_id(),
                       "status": (license_mod.activation_status()
                                  or {}).get("status"),
                       **({} if ok else {"error": str(msg)})},
                result="ok" if ok else "fail")
        except Exception:
            pass  # التدقيق لا يعطل التفعيل
        if ok:
            QMessageBox.information(self, "التفعيل", msg)
            self.act_code.clear()
        else:
            QMessageBox.warning(self, "التفعيل", msg)
        self.reload_settings()
        self._update_lic_chip()

    def open_activation_request(self):
        dlg = ActivationRequestDialog(self)
        dlg.exec()

    def reload_units_table(self):
        if not hasattr(self, "unit_table"):
            return
        rows = db.list_units()
        self.unit_table.setRowCount(len(rows))
        for i, u in enumerate(rows):
            self.unit_table.setItem(i, 0, QTableWidgetItem(u["name_ar"]))
            self.unit_table.setItem(i, 1, QTableWidgetItem(u["name_fr"]))
            self.unit_table.setItem(i, 2, QTableWidgetItem("نعم" if u["decimal"] else "لا"))
            b = QPushButton("✕")
            b.clicked.connect(lambda _, x=u["id"]: (db.delete_unit(x), self.reload_units_table()))
            self.unit_table.setCellWidget(i, 3, b)

    def add_unit(self):
        ar = self.new_unit_ar.text().strip()
        if not ar:
            return
        dec = 1 if self.new_unit_dec.currentIndex() == 1 else 0
        db.upsert_unit(ar, self.new_unit_fr.text().strip() or ar, dec)
        self.new_unit_ar.clear(); self.new_unit_fr.clear()
        self.reload_units_table()

    def reload_holds(self):
        if not hasattr(self, "hold_table"):
            return
        rows = db.list_holds()
        self.hold_table.setRowCount(len(rows))
        for i, h in enumerate(rows):
            self.hold_table.setItem(i, 0, QTableWidgetItem(str(h["id"])))
            self.hold_table.setItem(i, 1, QTableWidgetItem(h["created_at"]))
            b = QPushButton("استعادة")
            b.clicked.connect(lambda _, x=h["id"]: self.restore_hold(x))
            self.hold_table.setCellWidget(i, 2, b)

    def restore_hold(self, hid):
        data = db.pop_hold(hid)
        if not data:
            return
        self.cart = data.get("items") or []
        self.discount = data.get("discount") or 0
        self.refresh_cart()
        self.goto_page(0)
        QMessageBox.information(self, "ALASIL", "تمت استعادة السلة")

    def save_settings(self):
        db.set_setting("store_name", self.set_store.text())
        db.set_setting("store_phone", self.set_phone.text())
        db.set_setting("store_city", self.set_city.text())
        db.set_setting("tax_rate", str(self.set_tax.value() / 100.0))
        db.set_setting("font_size", str(self.font_slider.value()))
        modes = ["local", "server", "client"]
        db.set_setting("net_mode", modes[self.net_mode.currentIndex()])
        db.set_setting("net_host", self.net_host.text().strip())
        db.set_setting("net_port", str(self.net_port.value()))
        # §10: بلا افتراضي ضعيف — كلمة فارغة = الإبقاء على الحالية
        # (وضع مستقل لا يحتاج كلمة؛ الخادم يرفض غير القوي عند التشغيل)
        _pw_new = self.net_pw.text().strip()
        if _pw_new and len(_pw_new) < 8:
            QMessageBox.warning(
                self, "الشبكة",
                "كلمة سر الشبكة:8 أحرف على الأقل (اتركها فارغة للإبقاء "
                "على الحالية).")
            return
        if _pw_new:
            db.set_setting("net_password", _pw_new)
        self.apply_theme(self.font_slider.value())
        self._apply_network()
        # إعدادات TPE ضمن الحفظ العام — تُحفظ LAST: فشلها يمنع رسالة النجاح.
        # السلوك الموثَّق (مراجعة3B): باقي الإعدادات سبقت وحُفظت — التحذير
        # يعلن الحفظ الجزئي صراحةً (متوقَّع) ولا تظهر رسالة نجاح.
        if hasattr(self, "tpe_store") and not self.save_tpe_settings():
            QMessageBox.warning(
                self, "TPE",
                "حُفظت إعدادات البرنامج الأخرى — تعذّر حفظ إعدادات TPE "
                "(بقيت على قيمها السابقة):\n"
                "Autres réglages enregistrés — échec des réglages TPE "
                "(inchangés):\n"
                + (getattr(self, "_tpe_err", "") or
                   "تعذّر حفظ إعدادات TPE / Enregistrement TPE impossible"))
            return
        if hasattr(self, "l_tax"):
            self.l_tax.setText(f"الضريبة {self.set_tax.value():.0f}%" if self.lang == "ar" else f"TVA {self.set_tax.value():.0f}%")
        self.refresh_cart()
        if hasattr(self, "save_status"):
            self.save_status.show()
        QMessageBox.information(self, "ALASIL", "تم حفظ الإعدادات — الضريبة تُطبَّق على الفواتير الجديدة")

    def update_cust_label(self):
        if self.current_customer:
            c = self.current_customer
            self.cust.setText(f"👤  {c['name']}  •  دين {float(c.get('debt') or 0):,.0f} د.ج")
        else:
            self.cust.setText("👤  " + self.t("customer") + " (اضغط للاختيار)")

    def pick_customer(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("اختيار عميل يَدين")
        dlg.setMinimumSize(420, 420)
        lay = QVBoxLayout(dlg)
        s = QLineEdit(); s.setPlaceholderText("بحث بالاسم / الهاتف / الرمز")
        lst = QListWidget()
        lay.addWidget(s); lay.addWidget(lst)

        def fill():
            lst.clear()
            for c in db.list_customers(s.text()):
                it = QListWidgetItem(f"{c['code']} — {c['name']}  |  دين {c['debt']:.0f} / سقف {c['credit_limit']:.0f}")
                it.setData(Qt.UserRole, c["id"])
                lst.addItem(it)
        s.textChanged.connect(fill)
        fill()
        clr = QPushButton("زبون عام (بدون دين)")
        clr.clicked.connect(lambda: (setattr(self, "current_customer", None), self.update_cust_label(), dlg.accept()))
        lay.addWidget(clr)
        def choose():
            it = lst.currentItem()
            if not it:
                return
            self.current_customer = db.get_customer(it.data(Qt.UserRole))
            self.update_cust_label()
            dlg.accept()
        lst.itemDoubleClicked.connect(lambda _: choose())
        ok = QPushButton("اختيار")
        ok.clicked.connect(choose)
        lay.addWidget(ok)
        dlg.exec()

    def build_customers_page(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel("عملاء يَدين")
        title.setObjectName("pageTitle")
        title.setObjectName("pageTitle")
        add = QPushButton("+ إنشاء بطاقة عميل")
        add.setStyleSheet("background:#1769E8;color:#ffffff;border:none;border-radius:12px;padding:8px 16px;font-weight:700;")
        add.clicked.connect(lambda: self.edit_customer())
        self.c_search = QLineEdit(); self.c_search.setPlaceholderText("بحث عن عميل...")
        self.c_search.textChanged.connect(self.reload_customers)
        top.addWidget(title); top.addWidget(self.c_search, 1); top.addWidget(add)
        lay.addLayout(top)
        self.cust_table = QTableWidget(0, 8)
        self.cust_table.setHorizontalHeaderLabels(
            ["الرمز", "الاسم", "الهاتف", "الدين", "السقف", "بطاقة QR", "تسديد", "تعديل"]
        )
        chdr = self.cust_table.horizontalHeader()
        chdr.setMinimumSectionSize(56)
        chdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        chdr.setSectionResizeMode(1, QHeaderView.Stretch)
        for c in (5, 6, 7):
            chdr.setSectionResizeMode(c, QHeaderView.Interactive)
        self.cust_table.setColumnWidth(5, 104)
        self.cust_table.setColumnWidth(6, 84)
        self.cust_table.setColumnWidth(7, 56)
        self.cust_table.setStyleSheet("")
        lay.addWidget(self.cust_table)
        self.led_table = QTableWidget(0, 4)
        self.led_table.setHorizontalHeaderLabels(["التاريخ", "نوع", "المبلغ", "ملاحظة"])
        self.led_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.led_table.setStyleSheet("")
        lay.addWidget(QLabel("حركة آخر عميل محدد"))
        lay.addWidget(self.led_table)
        self.reload_customers()
        return w

    def reload_customers(self):
        if not hasattr(self, "cust_table"):
            return
        q = self.c_search.text() if hasattr(self, "c_search") else ""
        rows = db.list_customers(q)
        self.cust_table.setRowCount(len(rows))
        for i, c in enumerate(rows):
            vals = [c["code"], c["name"], c["phone"], f"{c['debt']:.2f}", f"{c['credit_limit']:.2f}"]
            for col, v in enumerate(vals):
                self.cust_table.setItem(i, col, QTableWidgetItem(str(v)))
            bq = QPushButton("بطاقة QR")
            bq.clicked.connect(lambda _, x=c["id"]: self.show_card(x))
            self.cust_table.setCellWidget(i, 5, bq)
            bp = QPushButton("تسديد")
            bp.clicked.connect(lambda _, x=c["id"]: self.pay_customer(x))
            self.cust_table.setCellWidget(i, 6, bp)
            be = QPushButton("✎")
            be.clicked.connect(lambda _, x=c: self.edit_customer(x))
            self.cust_table.setCellWidget(i, 7, be)

    def show_card(self, cid):
        c = db.get_customer(cid)
        if c:
            self._load_ledger(cid)
            CardDialog(c, self).exec()

    def _load_ledger(self, cid):
        rows = db.customer_ledger(cid)
        self.led_table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            kind = "دين" if r["kind"] == "debit" else "تسديد"
            for col, v in enumerate([r["created_at"], kind, f"{r['amount']:.2f}", r["note"] or ""]):
                self.led_table.setItem(i, col, QTableWidgetItem(v))

    def pay_customer(self, cid):
        c = db.get_customer(cid)
        if not c:
            return
        self._load_ledger(cid)
        dlg = QDialog(self); dlg.setWindowTitle("تسديد دين"); dlg.setMinimumWidth(320)
        f = QFormLayout(dlg)
        f.addRow(QLabel(f"{c['name']} — المتبقي {c['debt']:.2f} د.ج"))
        sp = QDoubleSpinBox(); sp.setRange(0, 1e9); sp.setValue(float(c["debt"] or 0))
        f.addRow("المبلغ", sp)
        ok = QPushButton("تأكيد التسديد")
        def go():
            try:
                db.pay_debt(cid, sp.value(), user_id=self.user.get("id"))
            except ValueError as e:
                QMessageBox.warning(dlg, "تسديد", str(e))
                return
            dlg.accept()
            try:
                db.settle_paid_reminders()
                self.reload_reminders()
            except Exception:
                pass
            self.reload_customers()
            if self.current_customer and self.current_customer["id"] == cid:
                self.current_customer = db.get_customer(cid)
                self.update_cust_label()
            QMessageBox.information(self, "ALASIL", "تم تسديد المبلغ")
        ok.clicked.connect(go); f.addRow(ok); dlg.exec()

    def edit_customer(self, c=None):
        dlg = QDialog(self)
        dlg.setWindowTitle("بطاقة عميل يَدين")
        dlg.setMinimumWidth(440)
        f = QFormLayout(dlg)
        name = QLineEdit(c["name"] if c else "")
        phone = QLineEdit(c["phone"] if c else "")
        nid = QLineEdit(c["national_id"] if c else "")
        addr = QLineEdit(c["address"] if c else "")
        city = QLineEdit(c["city"] if c else db.get_setting("store_city", "سطيف"))
        lim = QDoubleSpinBox(); lim.setRange(0, 1e9); lim.setValue(c["credit_limit"] if c else 10000)
        notes = QLineEdit(c["notes"] if c else "")
        for lab, wdg in [
            ("الاسم الكامل", name), ("الهاتف", phone), ("رقم التعريف", nid),
            ("العنوان", addr), ("المدينة", city), ("سقف الدين", lim), ("ملاحظات", notes),
        ]:
            f.addRow(lab, wdg)
        save = QPushButton("حفظ وإصدار البطاقة")
        save.setStyleSheet("background:#1769E8;color:#ffffff;padding:10px;border-radius:8px;font-weight:800;")
        def go():
            if not name.text().strip():
                QMessageBox.warning(dlg, "ALASIL", "أدخل اسم العميل")
                return
            data = {
                "name": name.text().strip(), "phone": phone.text().strip(),
                "national_id": nid.text().strip(), "address": addr.text().strip(),
                "city": city.text().strip(), "credit_limit": lim.value(),
                "notes": notes.text().strip(),
            }
            cid = db.upsert_customer(data, c["id"] if c else None)
            self.reload_customers()
            dlg.accept()
            self.show_card(cid)
        save.clicked.connect(go)
        f.addRow(save)
        dlg.exec()

    def build_specs_page(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(16, 12, 16, 14)
        lay.setSpacing(10)
        top = QHBoxLayout()
        title = QLabel("اختصاصات المتجر")
        title.setObjectName("pageTitle")
        title.setObjectName("pageTitle")
        add = QPushButton("+ اختصاص جديد")
        add.setStyleSheet("background:#1769E8;color:#ffffff;border:none;border-radius:12px;padding:8px 16px;font-weight:700;")
        add.clicked.connect(lambda: self.edit_spec())
        top.addWidget(title); top.addStretch(); top.addWidget(add)
        lay.addLayout(top)
        hint = QLabel("كل اختصاص له مكتب صور خاص (غلاف + معرض). مثال: خرداوات، ملابس، مواد غذائية…")
        hint.setStyleSheet("color:#718096;")
        lay.addWidget(hint)
        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        self.specs_host = QWidget()
        self.specs_grid = QGridLayout(self.specs_host)
        self.specs_grid.setSpacing(14)
        scroll.setWidget(self.specs_host)
        lay.addWidget(scroll)
        self.reload_specs()
        return w

    def reload_specs(self):
        if not hasattr(self, "specs_grid"):
            return
        while self.specs_grid.count():
            w = self.specs_grid.takeAt(0).widget()
            if w:
                w.deleteLater()
        specs = db.list_specs()
        cols = 4
        for i, s in enumerate(specs):
            self.specs_grid.addWidget(self._spec_card(s), i // cols, i % cols)

    def _spec_card(self, s):
        f = QFrame()
        f.setObjectName("productCard")
        fs = getattr(self, "font_size", 16)
        f.setFixedSize(210 + max(0, fs - 16), 250 + max(0, fs - 16))
        v = QVBoxLayout(f)
        cover = QLabel(); cover.setAlignment(Qt.AlignCenter); cover.setFixedHeight(110)
        cover.setStyleSheet(f"background:{s.get('color') or '#1769E8'};border-radius:12px;color:white;font-size:36px;")
        p = resolve_img(s.get("cover") or "")
        if p.is_file():
            cover.setPixmap(QPixmap(str(p)).scaled(190, 105, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
        else:
            cover.setText(s.get("emoji") or "🏪")
        v.addWidget(cover)
        n = QLabel(f"{s.get('emoji','')}  {s['name_ar']}")
        n.setStyleSheet("font-weight:800;color:#E9F1FE;")
        v.addWidget(n)
        d = QLabel(s.get("notes") or s.get("name_fr") or "")
        d.setStyleSheet("color:#718096;")
        d.setWordWrap(True)
        v.addWidget(d)
        nimg = len(db.spec_images(s["id"]))
        v.addWidget(QLabel(f"🖼  {nimg} صورة في المكتب"))
        row = QHBoxLayout()
        office = QPushButton("مكتب الصور")
        office.setCursor(Qt.PointingHandCursor)
        office.setStyleSheet("background:#1769E8;color:#ffffff;border:none;border-radius:10px;padding:6px;font-weight:700;")
        office.clicked.connect(lambda _, x=s: self.open_photo_office(x))
        ed = QPushButton("✎")
        ed.clicked.connect(lambda _, x=s: self.edit_spec(x))
        row.addWidget(office, 1); row.addWidget(ed)
        v.addLayout(row)
        return f

    def open_photo_office(self, spec):
        PhotoOffice(spec, self).exec()
        self.reload_specs()

    def edit_spec(self, s=None):
        dlg = QDialog(self)
        dlg.setWindowTitle("اختصاص")
        dlg.setMinimumWidth(400)
        f = QFormLayout(dlg)
        ar = QLineEdit(s["name_ar"] if s else "")
        fr = QLineEdit(s["name_fr"] if s else "")
        em = QLineEdit(s["emoji"] if s else "🏪")
        col = QLineEdit(s["color"] if s else "#1769E8")
        notes = QLineEdit(s["notes"] if s else "")
        f.addRow("الاسم عربي", ar)
        f.addRow("Nom FR", fr)
        f.addRow("أيقونة", em)
        f.addRow("لون", col)
        f.addRow("وصف", notes)
        save = QPushButton(self.t("save"))
        save.setStyleSheet("background:#1769E8;color:#ffffff;padding:8px;border-radius:8px;")
        def go():
            if not ar.text().strip():
                return
            db.upsert_spec({
                "name_ar": ar.text().strip(), "name_fr": fr.text().strip() or ar.text(),
                "emoji": em.text() or "🏪", "color": col.text(), "notes": notes.text(),
            }, s["id"] if s else None)
            dlg.accept()
            self.reload_specs()
        save.clicked.connect(go)
        f.addRow(save)
        if s:
            rm = QPushButton("حذف الاختصاص")
            rm.setStyleSheet("color:#DC4545;")
            rm.clicked.connect(lambda: (db.delete_spec(s["id"]), dlg.accept(), self.reload_specs()))
            f.addRow(rm)
        dlg.exec()

    def change_pin(self):
        pin = self.new_pin.text().strip()
        if len(pin) < 8:
            QMessageBox.warning(self, "ALASIL", "أدخل 8 أحرف على الأقل")
            return
        db.set_user_password(self.user["id"], pin, must_change=False)
        self.new_pin.clear()
        QMessageBox.information(self, "ALASIL", "تم تغيير كلمة السر")

    def _rebuild_password_rows(self):
        box = getattr(self, "pw_rows_box", None)
        if box is None:
            return
        while box.count():
            item = box.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self.pw_rows = {}
        for u in db.list_users():
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            role_icon = "👑" if u.get("role") == "admin" else "👤"
            name = u.get("display_name") or u.get("username") or ""
            who = QLabel(f"{role_icon} {name} ({u.get('username')})")
            who.setMinimumWidth(200)
            ed = QLineEdit()
            ed.setEchoMode(QLineEdit.Password)
            ed.setPlaceholderText("كلمة سر جديدة")
            btn = QPushButton("تغيير")
            btn.setStyleSheet(
                "background:#E9A23B;color:#142B4A;border:none;"
                "border-radius:8px;padding:8px 16px;font-weight:800;"
            )
            btn.clicked.connect(
                lambda _, uid=u["id"], f=ed, n=name: self._admin_change_password(uid, f, n)
            )
            h.addWidget(who)
            h.addWidget(ed, 1)
            h.addWidget(btn)
            box.addWidget(row)
            self.pw_rows[u.get("username")] = (ed, btn)

    def _admin_change_password(self, uid, field, name):
        is_admin = bool(
            self.user
            and (
                self.user.get("role") == "admin"
                or self.user.get("username") == "admin"
            )
        )
        if not is_admin:
            QMessageBox.warning(self, "ALASIL POS", "هذا الإجراء متاح للمدير فقط.")
            return
        if uid is None:
            QMessageBox.warning(self, "ALASIL POS", "حساب غير معروف.")
            return
        pw = field.text().strip()
        if len(pw) < 8:
            QMessageBox.warning(self, "ALASIL POS", "أدخل 8 أحرف على الأقل")
            return
        db.set_user_password(uid, pw, must_change=False)
        field.clear()
        QMessageBox.information(self, "ALASIL POS", f"تم تغيير كلمة سر {name}")

    def set_lang(self, lg):
        self.lang = lg
        self.apply_dir()
        for b, on in ((self.btn_ar, lg == "ar"), (self.btn_fr, lg == "fr")):
            b.setProperty("active", "true" if on else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        # refresh labels
        self.search.setPlaceholderText(self.t("search"))
        self.cart_title.setText(self.t("cart"))
        self.update_cust_label()
        self.empty_lbl.setText(self.t("empty"))
        if hasattr(self, "l_sub"):
            self.l_sub.setText(self.t("subtotal"))
            self.l_disc.setText(self.t("discount"))
            self.l_tax.setText(self.t("tax"))
        self.l_tot.setText(self.t("total"))
        self.pay_btn.setText("F10\n✓\n" + (self.t("pay") if hasattr(self, "t") else "دفع"))
        self.hold_btn.setText("F9\n💾\nحفظ")
        self.clr_btn.setText("🗑\nإلغاء")
        self.menu_btn.setText("☰   القائمة" if lg == "ar" else "☰  Menu")
        if hasattr(self, "quit_btn"):
            self.quit_btn.setText("خروج" if lg == "ar" else "Quitter")
        if hasattr(self, "calc_btn"):
            self.calc_btn.setText("🖩  حاسبة" if lg == "ar" else "🖩  Calculatrice")
        self.rebuild_nav_menu()
        self.rebuild_sidebar()
        cur = self.pages.currentIndex() if hasattr(self, "pages") else 0
        for key, pg in self._nav_map:
            if pg == cur:
                self.page_chip.setText(self.nav_label(key))
                if hasattr(self, "page_sub"):
                    self.page_sub.setText(self.nav_label(key, other=True))
                break
        if hasattr(self, "pos_title"):
            self.pos_title.setText(self.nav_label("pos"))
        if hasattr(self, "stat_sales"):
            self.stat_sales._lbl.setText(self.t("today_sales"))
            self.stat_inv._lbl.setText(self.t("today_count"))
            self.stat_stock._lbl.setText(self.t("stock"))
        self.user_lbl.setText("●  " + self.user["display_name"] + "\n●  " + self.t("online"))
        self.print_btn.setText("🖨\n" + ("طباعة F9" if lg == "ar" else "Print F9"))
        self.ret_btn.setText("↩\nإرجاع")
        self.rebuild_cats()
        self.refresh_products()
        self.refresh_cart()
        self.refresh_stats()
        if hasattr(self, "_apply_tpe_texts"):
            self._apply_tpe_texts()
        self.tick()
        self._fit_top()

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self._relayout)
        QTimer.singleShot(80, self._relayout)
        QTimer.singleShot(250, self._relayout)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if getattr(self, "_laid", False):
            QTimer.singleShot(40, self._relayout)

    def _relayout(self):
        self._laid = True
        try:
            self.root_lay.activate()
        except Exception:
            pass
        if hasattr(self, "pages"):
            self.pages.updateGeometry()
            cw = self.pages.currentWidget()
            if cw:
                cw.show()
                lay = cw.layout()
                if lay:
                    lay.activate()
                cw.updateGeometry()
        w = max(self.width(), 640)
        last = getattr(self, "_last_w", 0)
        if hasattr(self, "pos_split") and abs(w - last) > 48:
            self._last_w = w
            total = self.pages.width() if self.pages.width() > 200 else w
            frac = 0.46 if w < 1024 else 0.36 if w < 1600 else 0.32
            k = max(200, min(int(total * 0.5), int(total * frac)))
            self.pos_split.setSizes([max(280, total - k), k])
        if hasattr(self, "ticket_stack"):
            self.ticket_stack.update()
        self.refresh_cart()
        self._fit_top()
        self.update()

    def _fit_top(self):
        """إخفاء تدريجي لعناصر زخرفية في الشريط العلوي عند ضيق العرض (عرض فقط)."""
        if not hasattr(self, "top") or not hasattr(self, "page_chip"):
            return
        lay = self.top.layout()
        if lay is None:
            return
        cands = [
            self.page_chip,
            getattr(self, "page_sub", None),
            getattr(self, "user_lbl", None),
        ]
        for c in cands:
            if c is not None:
                c.show()
        lay.activate()
        avail = self.top.width() or self.width() or 1280
        for c in cands:
            if c is None:
                continue
            if self.top.minimumSizeHint().width() <= avail:
                break
            c.hide()
            lay.activate()

    def tick(self):
        now = datetime.now()
        if now.second % 10 == 0:
            self._update_lic_chip()
        if self.lang == "ar":
            days = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]
            txt = f"📅 {days[now.weekday()]} {now:%d/%m}  ⏱ {now:%H:%M}"
        else:
            txt = now.strftime("📅 %a %d/%m  ⏱ %H:%M")
        self.clock.setText(txt)


class SplashWindow(QWidget):
    STEPS = [
        (8, "تحضير بيئة التشغيل..."),
        (22, "تجميع ملفات البرنامج..."),
        (40, "تحميل قاعدة البيانات..."),
        (58, "تهيئة النماذج والفواتير..."),
        (74, "تشغيل خدمات الشبكة والماسح..."),
        (88, "تجهيز واجهة نقطة البيع..."),
        (100, "البرنامج جاهز للعمل"),
    ]

    def __init__(self, on_ready):
        super().__init__()
        self.setObjectName("splashWnd")
        self.on_ready = on_ready
        self.setWindowTitle("ALASIL POS")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        pal = self.palette()
        pal.setColor(QPalette.Window, QColor("#0E1729"))
        self.setAutoFillBackground(True)
        self.setPalette(pal)
        self.resize(640, 380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 36, 40, 36)
        logo = QLabel("ALASIL POS")
        logo.setAlignment(Qt.AlignCenter)
        logo.setStyleSheet("color:#FFFFFF;font-size:42px;font-weight:900;")
        sub = QLabel("نظام نقاط البيع — جاري التجميع")
        sub.setAlignment(Qt.AlignCenter)
        sub.setStyleSheet("color:#DCE5F3;font-size:16px;")
        self.msg = QLabel("بدء التشغيل...")
        self.msg.setAlignment(Qt.AlignCenter)
        self.msg.setStyleSheet("color:#8FA3C2;font-size:14px;padding-top:18px;")
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setTextVisible(True)
        self.bar.setFormat("%p%")
        self.bar.setMinimumHeight(22)
        self.bar.setStyleSheet(
            "QProgressBar{background:#142B4A;border:1px solid #1257C4;border-radius:8px;"
            "color:#fff;font-weight:800;text-align:center;}"
            "QProgressBar::chunk{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
            "stop:0 #16A36A, stop:1 #142B4A);border-radius:7px;}"
        )
        lay.addStretch()
        lay.addWidget(logo)
        lay.addWidget(sub)
        lay.addWidget(self.msg)
        lay.addWidget(self.bar)
        lay.addStretch()
        self._i = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(90)

    def _tick(self):
        target, text = self.STEPS[min(self._i, len(self.STEPS) - 1)]
        v = self.bar.value()
        if v < target:
            self.bar.setValue(min(target, v + 2))
            self.msg.setText(text)
            if self.bar.value() in (22, 40):
                try:
                    db.init_db()
                except Exception as ex:
                    # خطأ قاعدة البيانات لا يُبتلع بصمت (شرط10.9)
                    self._timer.stop()
                    self.msg.setText(f"خطأ في قاعدة البيانات: {ex}")
                    self.msg.setStyleSheet("color:#DC4545;")
                    QMessageBox.critical(
                        self, "ALASIL",
                        f"تعذّر فتح قاعدة البيانات:\n{ex}\n\n"
                        f"المجلد: {db.APP_DIR}\n"
                        "تأكد من صلاحية الكتابة ثم أعد التشغيل."
                    )
                    return
            return
        if self._i < len(self.STEPS) - 1:
            self._i += 1
            return
        self._timer.stop()
        QTimer.singleShot(350, self._done)

    def _done(self):
        self.close()
        self.on_ready()


def main():
    # Qt requires the static DPI policy before constructing QApplication.
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName("ALASIL POS")
    font = QFont("Segoe UI", 10)
    app.setFont(font)
    # تحميل الهوية على مستوى التطبيق منذ البداية — شاشات الدخول/البداية/القفل
    # تظهر منسّقة قبل إنشاء النافذة الرئيسية (تطابق حجم18 افتراضياً؛
    # apply_theme يعيد التحميل بالحجم/الثيم المحفوظ بعد الدخول)
    try:
        _tpl0 = (ROOT / "styles.qss").read_text(encoding="utf-8")
        app.setStyleSheet(_tpl0.format(
            base=18, sm=18, md=21, lg=25, xl=30, xxl=36, xs=12, xxxl=48))
    except Exception:
        pass
    holder = {"win": None, "login": None, "act": None, "splash": None}

    def start(user):
        lg = holder.get("login")
        if lg:
            lg.hide()
        w = MainWindow(user)
        holder["win"] = w
        w.showMaximized()
        w.raise_()
        w.activateWindow()
        QTimer.singleShot(30, w._relayout)
        QTimer.singleShot(200, w._relayout)
        if lg:
            lg.close()

    def after_login(user):
        # الفترة التجريبية حسب TRIAL_DAYS: البرنامج يفتح بدون تفعيل،
        # وبعد انتهائها تظهر صفحة التفعيل (للمدير فقط).
        if not license_mod.activation_required():
            start(user)
            return
        if user.get("role") != "admin":
            QMessageBox.warning(
                None, "انتهت الفترة التجريبية",
                f"انتهت الفترة التجريبية ({license_mod.TRIAL_DAYS} يوماً). "
                "اطلب من المدير (admin) إدخال كود التفعيل."
            )
            return
        def after_act():
            if holder.get("act"):
                holder["act"].close()
            start(user)
        act = ActivationWindow(after_act)
        holder["act"] = act
        if holder.get("login"):
            holder["login"].hide()
        act.showMaximized()

    def after_splash():
        try:
            db.init_db()
        except Exception as ex:
            QMessageBox.critical(
                None, "ALASIL",
                f"تعذّر فتح قاعدة البيانات:\n{ex}\n\n"
                f"المجلد: {db.APP_DIR}\n"
                "لن يبدأ البرنامج بدون قاعدة بيانات سليمة."
            )
            sys.exit(1)
        login = LoginWindow(after_login)
        holder["login"] = login
        login.showMaximized()

    splash = SplashWindow(after_splash)
    holder["splash"] = splash
    splash.show()
    qr = splash.frameGeometry()
    cp = QApplication.primaryScreen().availableGeometry().center()
    qr.moveCenter(cp)
    splash.move(qr.topLeft())
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
