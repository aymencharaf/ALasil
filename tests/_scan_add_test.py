"""اختبار: مسح باركود غير مسجّل → فتح «إضافة منتج» بالباركود جاهزاً.

يفحص: مسح الهاتف يفتح النافذة معبّأة، مربع البحث (نص غير باركود) لا يفتح،
المنتج الموجود يُضاف للسلة، والموظف بلا صلاحية لا تُفتح النافذة.
"""

import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(tempfile.mkdtemp(prefix="scan_add_test_"))

PASS = 0
FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok: {name}")
    else:
        FAIL += 1
        print(f"  FAIL: {name}  {detail}")


def open_add_dialogs(app):
    """نافذة الإضافة المفتوحة حالياً."""
    out = []
    for d in app.topLevelWidgets():
        if d.isVisible() and d.windowTitle() == "إضافة منتج":
            out.append(d)
    return out


def main():
    import database as db
    db.init_db()

    # منتج مسجّل + منتج آخر للتحقق من السلة
    db.upsert_product({
        "sku": "SK-1", "barcode": "613000000001", "name_ar": "ماء معدني",
        "name_fr": "Eau", "category_id": 2, "price": 50, "cost": 40,
        "stock": 10, "unit": "وحدة", "emoji": "💧",
    })

    from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox
    from PySide6.QtGui import QFont
    from PySide6.QtCore import QTimer
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))

    # نمنع نوافذ QMessageBox الحجبية في الاختبار
    orig_warn, orig_info, orig_crit = (QMessageBox.warning,
                                       QMessageBox.information,
                                       QMessageBox.critical)
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.Ok)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.Ok)
    QMessageBox.critical = staticmethod(lambda *a, **k: QMessageBox.Ok)

    user = db.apply_role_permissions(
        {"id": 1, "username": "admin", "display_name": "م",
         "role": "admin", "permissions": "all"})
    from main import MainWindow
    win = MainWindow(user)
    win._suppress_rem_check = True
    win.resize(1280, 800)
    win.show()
    app.processEvents()

    try:
        # ----------1 مسح هاتف باركود جديد ----------
        print("[1] مسح هاتف → إضافة منتج")
        found = {}

        def grab1():
            dlgs = open_add_dialogs(app)
            if not dlgs:
                found["err"] = "no dialog"
                return
            d = dlgs[0]
            codes = [le.text() for le in d.findChildren(QLineEdit)]
            found["barcode"] = "999888777666" in codes
            found["lines"] = len(codes)
            try:
                (ROOT / "_shots").mkdir(exist_ok=True)
                d.grab().save(str(ROOT / "_shots" / "scan_add_dialog.png"))
            except Exception:
                pass
            d.close()

        QTimer.singleShot(400, grab1)
        win.apply_scanned_code("999888777666", from_scan=True)  # يحجب حتى الإغلاق
        check("نافذة «إضافة منتج» انفتحت", "err" not in found, str(found))
        check("الباركود معبّأ في الحقل", found.get("barcode") is True, str(found))

        # ----------2 المنتج الموجود → سلة ----------
        print("[2] منتج مسجّل → السلة")
        before = win.cart_rows.count() if hasattr(win, "cart_rows") else None
        n_before = win.v_count.text() if hasattr(win, "v_count") else ""
        win.apply_scanned_code("613000000001", from_scan=True)
        app.processEvents()
        check("لا نافذة إضافة عند وجود المنتج",
              len(open_add_dialogs(app)) == 0)
        status = win.statusBar().currentMessage()
        check("أُضيف للسلة (شريط الحالة يشير للمنتج)",
              "ماء معدني" in status, status)

        # ----------3 مربع البحث: نص عادي لا يفتح النافذة ----------
        print("[3] بحث عادي")
        win.search.setText("مياه غير موجودة")
        win.try_barcode()
        app.processEvents()
        check("نص غير باركود لا يفتح نافذة الإضافة",
              len(open_add_dialogs(app)) == 0)

        # ----------4 مربع البحث: باركود رقمي يفتح ----------
        print("[4] باركود في مربع البحث")
        win.search.setText("555444333222")
        found2 = {}

        def grab2():
            dlgs = open_add_dialogs(app)
            if dlgs:
                codes = [le.text() for le in dlgs[0].findChildren(QLineEdit)]
                found2["barcode"] = "555444333222" in codes
                dlgs[0].close()
            else:
                found2["err"] = "no dialog"

        QTimer.singleShot(400, grab2)
        win.try_barcode()  # يحجب حتى الإغلاق
        check("باركود رقمي في البحث يفتح النافذة معبّأة",
              found2.get("barcode") is True, str(found2))

        # ----------5 موظف بلا صلاحية منتجات ----------
        print("[5] حارس الصلاحيات")
        emp_row = db.authenticate_user("admin123", "123")
        if emp_row:
            win2 = MainWindow(db.apply_role_permissions(emp_row))
            win2._suppress_rem_check = True
            win2.resize(1000, 700)
            win2.show()
            app.processEvents()
            win2.apply_scanned_code("111222333444", from_scan=True)
            app.processEvents()
            check("الموظف: بلا نافذة إضافة (تحذير فقط)",
                  len(open_add_dialogs(app)) == 0)
            win2.close()

        print(f"\nRESULT: PASS={PASS} FAIL={FAIL}")
        print("ALL OK" if FAIL == 0 else "HAS FAILURES")
        return FAIL
    finally:
        QMessageBox.warning = orig_warn
        QMessageBox.information = orig_info
        QMessageBox.critical = orig_crit
        win.close()


if __name__ == "__main__":
    try:
        sys.exit(1 if main() else 0)
    except Exception:
        traceback.print_exc()
        sys.exit(2)
