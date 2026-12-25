# -*- coding: utf-8 -*-
"""ALASIL POS — لوحة التحكم (الصفحة الرئيسية).

تطابق الرسم التخطيطي: بطاقات إحصائيات + إجراءات سريعة + رسم مبيعات7 أيام
+ توزيع الفئات + حالة النظام + آخر العمليات + الدعم الفني.
واجهات فقط — تقرأ قاعدة البيانات بلا أي تعديل عليها (read-only).
"""
from datetime import datetime, timedelta

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget,
)

import database as db
import ui_kit
from charts import BarChartWidget, DonutChartWidget, chart_card

_DAY_ABBR_AR = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def _money(v):
    try:
        return f"{float(v):,.2f} د.ج"
    except (TypeError, ValueError):
        return "—"


class DashboardPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(14)

        # ===== العمود المحتوى =====
        content = QVBoxLayout()
        content.setSpacing(12)
        root.addLayout(content, 1)

        # صف بطاقات الإحصائيات (§7)
        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        self.st_sales = ui_kit.stat_card("مبيعات اليوم", "—", "blue", "💰")
        self.st_count = ui_kit.stat_card("عدد الفواتير", "—", "green", "🧾")
        self.st_profit = ui_kit.stat_card("ربح اليوم", "—", "navy", "📈")
        self.st_low = ui_kit.stat_card("مخزون منخفض", "—", "orange", "⚠️")
        for c in (self.st_sales, self.st_count, self.st_profit, self.st_low):
            stats_row.addWidget(c)
        content.addLayout(stats_row)

        # صف الرسوم البيانية
        charts_row = QHBoxLayout()
        charts_row.setSpacing(12)
        self.bar = BarChartWidget()
        self.donut = DonutChartWidget()
        charts_row.addWidget(chart_card("المبيعات خلال7 أيام", self.bar), 2)
        charts_row.addWidget(chart_card("توزيع الفئات", self.donut), 1)
        content.addLayout(charts_row, 1)

        # صف السفلي: حالة النظام + آخر العمليات + الدعم الفني
        bottom = QHBoxLayout()
        bottom.setSpacing(12)

        # حالة النظام
        f_status, lay_st = ui_kit.section_card("حالة النظام", "System status")
        self.chip_lic = ui_kit.chip("…", "info")
        self.chip_net = ui_kit.chip("…", "info")
        self.chip_low = ui_kit.chip("…", "warning")
        self.chip_user = ui_kit.chip("…", "info")
        for lab, ch in (("الترخيص", self.chip_lic), ("الاتصال", self.chip_net),
                        ("المخزون", self.chip_low), ("المستخدم", self.chip_user)):
            row = QHBoxLayout()
            lb = QLabel(lab)
            lb.setObjectName("toolbarLabel")
            row.addWidget(lb)
            row.addStretch()
            row.addWidget(ch)
            lay_st.addLayout(row)
        bottom.addWidget(f_status, 1)

        # آخر العمليات
        f_ops, lay_op = ui_kit.section_card("آخر العمليات", "Dernières opérations")
        self.ops = ui_kit.make_table(["الفاتورة", "المبلغ", "الوقت"], stretch_col=0)
        self.ops.setMinimumHeight(150)
        lay_op.addWidget(self.ops)
        bottom.addWidget(f_ops, 2)

        # الدعم الفني
        f_help, lay_h = ui_kit.section_card("الدعم الفني", "Support technique")
        lay_h.setAlignment(Qt.AlignCenter)
        ill = ui_kit.illustration("support", 92)
        lay_h.addWidget(ill, 0, Qt.AlignCenter)
        hint = QLabel("فريق الدعم متاح عبر واتساب\nلأي مشكلة أو استفسار")
        hint.setObjectName("emptySub")
        hint.setAlignment(Qt.AlignCenter)
        lay_h.addWidget(hint)
        help_btn = ui_kit.button("تواصل مع الدعم", "primary", height=ui_kit.BTN_H,
                                 on_click=self._support)
        lay_h.addWidget(help_btn)
        lay_h.addStretch()
        bottom.addWidget(f_help, 1)

        content.addLayout(bottom)

        # ===== العمود الجانبي: إجراءات سريعة (§3) =====
        f_quick, lay_q = ui_kit.section_card("إجراءات سريعة", "Actions rapides")
        f_quick.setFixedWidth(212)
        lay_q.setSpacing(10)
        b_sale = ui_kit.button("🛒  بيع جديد", "primary", height=ui_kit.BTN_H_LG,
                               on_click=lambda: self.main.goto_page(0))
        b_prod = ui_kit.button("＋  إضافة منتج", "success", height=ui_kit.BTN_H_LG,
                               on_click=self._add_product)
        b_rep = ui_kit.button("📊  التقارير", "secondary", height=ui_kit.BTN_H,
                              on_click=lambda: self.main.goto_page(4))
        b_cust = ui_kit.button("👥  العملاء", "secondary", height=ui_kit.BTN_H,
                               on_click=lambda: self.main.goto_page(5))
        for b in (b_sale, b_prod, b_rep, b_cust):
            lay_q.addWidget(b)
        lay_q.addStretch()
        root.addWidget(f_quick)

        self.refresh()

    # ===== فتح نافذة إضافة منتج (وظيفة موجودة) =====
    def _add_product(self):
        self.main.goto_page(1)
        self.main.edit_product()

    def _support(self):
        from urllib.parse import quote
        try:
            from main import open_whatsapp
            open_whatsapp("https://wa.me/213772874722?text=" +
                          quote("مرحباً، أحتاج مساعدة في برنامج ALASIL POS"))
        except Exception:
            pass

    # ===== تحديث البيانات (قراءة فقط) =====
    def refresh(self):
        try:
            n, s = db.sales_today()
            self.st_sales._val.setText(_money(s))
            self.st_count._val.setText(str(n))
        except Exception:
            pass
        try:
            profit = db.profit_report("day").get("net", 0)
            self.st_profit._val.setText(_money(profit))
        except Exception:
            pass
        try:
            low = db.low_stock(5)
            self.st_low._val.setText(f"{len(low)} منتج")
            self.chip_low.setText(f"{len(low)} منخفض" if low else "جيد")
            self.chip_low.setProperty("kind", "warning" if low else "success")
            self.chip_low.style().unpolish(self.chip_low)
            self.chip_low.style().polish(self.chip_low)
        except Exception:
            pass
        try:
            ok = False
            import license as _lic
            ok = bool(_lic.is_activated())
            self.chip_lic.setText("مفعّل" if ok else "يتطلب تفعيل")
            self.chip_lic.setProperty("kind", "success" if ok else "danger")
        except Exception:
            self.chip_lic.setText("غير معروف")
            self.chip_lic.setProperty("kind", "warning")
        self.chip_lic.style().unpolish(self.chip_lic)
        self.chip_lic.style().polish(self.chip_lic)
        try:
            net = getattr(self.main, "net_chip", None)
            txt = net.text() if net is not None else "وضع مستقل"
            self.chip_net.setText(txt.replace("●", "").strip() or "مستقل")
            self.chip_net.setProperty("kind", "info")
            self.chip_net.style().unpolish(self.chip_net)
            self.chip_net.style().polish(self.chip_net)
        except Exception:
            pass
        try:
            u = self.main.user or {}
            role = "مدير" if u.get("role") == "admin" else "موظف"
            self.chip_user.setText(f"{u.get('display_name', '')} · {role}")
        except Exception:
            pass
        self._load_ops()
        self._load_charts()

    def _load_ops(self):
        try:
            rows = db.recent_sales(6)
            self.ops.setRowCount(len(rows))
            for r, sale in enumerate(rows):
                created = str(sale.get("created_at") or "")
                hhmm = created[11:16] if len(created) >= 16 else created
                vals = (str(sale.get("invoice_no") or "—"),
                        _money(sale.get("total")), hhmm)
                for c, v in enumerate(vals):
                    it = self.ops.item(r, c)
                    if it is None:
                        from PySide6.QtWidgets import QTableWidgetItem
                        it = QTableWidgetItem(v)
                        self.ops.setItem(r, c, it)
                    else:
                        it.setText(v)
        except Exception:
            pass

    def _load_charts(self):
        # مبيعات آخر7 أيام
        try:
            conn = db.get_conn()
            rows = conn.execute(
                "SELECT date(created_at) d, COALESCE(SUM(total),0) s FROM sales "
                "WHERE status='completed' AND date(created_at, 'localtime') >= date('now','localtime','-6 days') "
                "GROUP BY d ORDER BY d").fetchall()
            conn.close()
            m = {str(r[0]): float(r[1] or 0) for r in rows}
            labels, values = [], []
            today = datetime.now().date()
            for i in range(7):
                day = today - timedelta(days=6 - i)
                labels.append(day.strftime("%d/%m"))
                values.append(m.get(day.strftime("%Y-%m-%d"), 0))
            self.bar.set_data(labels, values)
        except Exception:
            self.bar.set_data([], [])
        # توزيع الفئات
        try:
            conn = db.get_conn()
            rows = conn.execute(
                "SELECT COALESCE(NULLIF(c.name_ar,''),'غير مصنّف') nm, COUNT(p.id) n "
                "FROM products p LEFT JOIN categories c ON c.id=p.category_id "
                "WHERE p.active=1 GROUP BY p.category_id ORDER BY n DESC LIMIT 6").fetchall()
            conn.close()
            self.donut.set_data([(str(r[0]), int(r[1] or 0)) for r in rows])
        except Exception:
            self.donut.set_data([])
