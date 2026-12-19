"""اختبار شاشة الجملة بعد إزالة شرائح التصنيفات وشبكة البطاقات.

يفحص: غياب الشبكة/الشرائح · الإضافة من البحث (باركود تام / اسم وحيد /
عدة نتائج / غير موجود) · النغمة للباركود · العدّاد · التذكرة والحالة الفارغة.
"""
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_whs_")))

import database as db  # noqa: E402


def ok(msg):
    print(f"OK: {msg}")


def main():
    db.init_db()
    user = db.apply_role_permissions(
        {"id": 1, "username": "admin", "display_name": "مدير النظام",
         "role": "admin", "permissions": "all"})

    prods = db.fetch_products()
    conn = db.get_conn()
    # منتج جملة فريد الاسم + باركوده
    p_bar = prods[0]
    conn.execute("UPDATE products SET wholesale_price=80, name_ar='لبن رائب' WHERE id=?",
                 (p_bar["id"],))
    # منتجان باسم متداخل لفحص عدم اليقين
    p2, p3 = prods[1], prods[2]
    conn.execute("UPDATE products SET wholesale_price=50, name_ar='لبن طازج كيلو' WHERE id=?",
                 (p2["id"],))
    conn.execute("UPDATE products SET wholesale_price=60, name_ar='لبن مسلي لتر' WHERE id=?",
                 (p3["id"],))
    # منتج فريد مختلف للاسم (غير منتج الباركود — لتجنب الدمج)
    p_name = prods[4]
    conn.execute("UPDATE products SET wholesale_price=70, name_ar='فول مدمس عبوة' WHERE id=?",
                 (p_name["id"],))
    # منتج بلا سعر جملة (لا يُعرض/لا يُضاف)
    p_out = prods[3]
    conn.execute("UPDATE products SET wholesale_price=0 WHERE id=?", (p_out["id"],))
    conn.commit()
    conn.close()

    from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QMessageBox
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont

    beeps = {"n": 0}
    QApplication.beep = classmethod(lambda cls: beeps.__setitem__("n", beeps["n"] + 1))

    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))
    from main import MainWindow
    win = MainWindow(user)
    win.resize(1280, 720)
    win.show()
    app.processEvents()
    win.goto_page(9)
    app.processEvents()
    ws = win.ws_page

    def accept_qty_soon():
        """قبول نافذة الكمية تلقائياً (بلا تعليق)."""
        def _find():
            for d in app.topLevelWidgets():
                if isinstance(d, QDialog) and d.isVisible() \
                        and d.windowTitle() == "كمية الجملة":
                    d.accept()
                    return True
        QTimer.singleShot(250, _find)
        QTimer.singleShot(4000, _find)  # شبكة أمان

    # =====1 الإزالة =====
    assert not hasattr(ws, "grid"), "product grid must be removed"
    assert not hasattr(ws, "cat_row"), "category chips must be removed"
    assert not hasattr(ws, "rebuild_cats"), "rebuild_cats must be removed"
    texts = [b.text() for b in ws.findChildren(QPushButton)]
    assert "مواد غذائية" not in texts and "الكل" not in texts, \
        f"category chips still present: {texts[:10]}"
    ok("network + category chips removed")

    # البنية الباقية
    assert ws.count_chip.objectName() == "countChip"
    assert ws.v_tot.objectName() == "totalBig"
    assert ws.ticket_stack.count() == 2
    assert ws.search.objectName() == "search"
    ok("remaining structure intact (banner/ticket/search/keys)")

    # =====2 باركود تام + Enter → إضافة + نغمة =====
    n0 = beeps["n"]
    ws.search.setText(str(p_bar["barcode"]))
    app.processEvents()
    assert beeps["n"] == n0 + 1, "barcode beep while typing full code"
    accept_qty_soon()
    ws.search_return()
    app.processEvents()
    assert len(ws.cart) == 1, f"barcode add failed: {ws.cart}"
    assert ws.search.text() == "", "search must clear after add"
    assert ws.count_chip.text().startswith("1 سطر")
    assert ws.ticket_stack.currentIndex() == 1
    ok("Enter on exact barcode → added + beep + cleared")

    # =====3 اسم وحيد → إضافة =====
    accept_qty_soon()
    with mock.patch("main.QMessageBox.warning") as wmock, \
         mock.patch("main.QMessageBox.information") as imock:
        ws.search.setText("فول مدمس عبوة")
        app.processEvents()
        ws.search_return()
        app.processEvents()
        assert not wmock.called and not imock.called, "unique name must not warn"
    assert len(ws.cart) == 2, f"unique-name add failed: {ws.cart}"
    ok("unique name → added silently")

    # =====4 عدة نتائج → رسالة بلا إضافة =====
    with mock.patch("main.QMessageBox.information") as imock:
        ws.search.setText("لبن")
        app.processEvents()
        ws.search_return()
        app.processEvents()
        assert imock.called, "ambiguous results must show info"
        assert "نتائج" in imock.call_args[0][2], imock.call_args[0]
    assert len(ws.cart) == 2, "ambiguous must not add"
    ok("ambiguous name → message, no wrong add")

    # =====5 غير موجود / بلا سعر جملة → تحذير =====
    with mock.patch("main.QMessageBox.warning") as wmock:
        ws.search.setText("غير موجود أصلاًxyz")
        app.processEvents()
        ws.search_return()
        app.processEvents()
        assert wmock.called, "missing product must warn"
    with mock.patch("main.QMessageBox.warning") as wmock:
        ws.search.setText(str(p_out["barcode"]))
        app.processEvents()
        ws.search_return()
        app.processEvents()
        assert wmock.called, "non-wholesale barcode must warn"
    assert len(ws.cart) == 2
    ok("missing / non-wholesale → warning, no add")

    # =====6 العدّاد والحالة الفارغة =====
    ws.search.setText("لبن")
    app.processEvents()
    assert "· 3 منتج" in ws.count_chip.text(), ws.count_chip.text()
    ws.search.setText("")
    app.processEvents()
    assert "· 0 منتج" in ws.count_chip.text()
    ws.clear()
    app.processEvents()
    assert ws.ticket_stack.currentIndex() == 0
    assert ws.v_tot.text().startswith("0")
    ok("count chip + empty state")

    print("ALL OK")


if __name__ == "__main__":
    main()
