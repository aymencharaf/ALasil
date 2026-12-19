"""اختبار المهام الأربع: مسح الهاتف · بطاقة العميل QR · زر حذف السلة · فاتورة حرارية.

1) مسح مزدوج للمنتج → كمية+1 بلا نافذة إضافة · QR بطاقة عميل → تحديد العميل
   (لا نافذة إضافة) · نص عشوائي → بلا نافذة · باركود رقمي غير مسجّل → نافذة.
2) زر🗑 في سلة POS وسلة الجملة (5 أعمدة) يحذف السطر.
3) PayDialog خيار «طباعة حرارية شريطية» + حفظ الإعداد.
4) thermal_receipt_html محتوى ضيق80مم + الطباعة (معايرة مُزاء).
"""
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_sct_")))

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


def main():
    from PySide6.QtWidgets import QApplication, QCheckBox, QPushButton
    app = QApplication.instance() or QApplication(sys.argv)
    from PySide6.QtGui import QFont
    app.setFont(QFont("Sans Serif", 10))

    import database as db
    db.init_db()
    user = db.apply_role_permissions(
        {"id": 1, "username": "admin", "display_name": "مدير",
         "role": "admin", "permissions": "all"})
    from main import MainWindow, PayDialog
    win = MainWindow(user)
    win.resize(1280, 720)
    win.show()
    app.processEvents()
    win.goto_page(0)
    app.processEvents()

    # =====1 مسح الهاتف =====
    print("[1] مسح الهاتف")
    p = db.fetch_products()[0]
    code = str(p["barcode"])
    with mock.patch.object(win, "edit_product") as ep:
        win.apply_scanned_code(code, from_scan=True)
        app.processEvents()
        check("المسح الأول يضيف بلا نافذة", len(win.cart) == 1 and not ep.called)
        win.apply_scanned_code(code, from_scan=True)
        app.processEvents()
        check("المسح الثاني كمية+1 بلا نافذة",
              len(win.cart) == 1 and win.cart[0]["qty"] == 2 and not ep.called,
              f"qty={win.cart[0]['qty'] if win.cart else None} edit={ep.called}")

    # QR بطاقة عميل → تحديد العميل بلا نافذة
    custs = db.list_customers()
    if custs:
        payload = db.customer_payload(custs[0])
        with mock.patch.object(win, "edit_product") as ep:
            win.apply_scanned_code(payload, from_scan=True)
            app.processEvents()
            check("QR العميل يحدّد العميل بلا نافذة",
                  win.current_customer is not None
                  and win.current_customer["id"] == custs[0]["id"]
                  and not ep.called,
                  str(win.current_customer and win.current_customer.get("name")))
            check("وسم العميل محدّث", win.cust.text() != "")
    else:
        check("عملاء موجودون للاختبار", False, "no customers")

    # نص عشوائي (QR غير منتج) → بلا نافذة إضافة
    with mock.patch.object(win, "edit_product") as ep:
        win.apply_scanned_code("ALASIL-OTHER|text code", from_scan=True)
        app.processEvents()
        check("نص غير باركود لا يفتح نافذة الإضافة", not ep.called)
    with mock.patch.object(win, "edit_product") as ep:
        win.apply_scanned_code("SOME TEXT QR", from_scan=True)
        app.processEvents()
        check("نص بمسافات لا يفتح نافذة الإضافة", not ep.called)
    # باركود رقمي غير مسجّل → يفتح النافذة (سلوك مفيد محفوظ)
    with mock.patch.object(win, "edit_product") as ep:
        win.apply_scanned_code("999888777666", from_scan=True)
        app.processEvents()
        check("باركود رقمي غير مسجّل يفتح نافذة الإضافة", ep.called)

    # =====2 أزرار حذف السلة =====
    print("[2] زر🗑 في السلة")
    win.cart = [
        {"id": p["id"], "name": "صنف أ", "price": 10.0, "qty": 1, "unit": "قطعة"},
        {"id": p["id"] + 900, "name": "صنف ب", "price": 20.0, "qty": 2, "unit": "قطعة"},
    ]
    win.refresh_cart()
    app.processEvents()
    check("POS:5 أعمدة", win.cart_table.columnCount() == 5)
    hdr = [win.cart_table.horizontalHeaderItem(c).text() for c in range(5)]
    check("آخر عمود «حذف»", hdr[4] == "حذف", str(hdr))
    b0 = win.cart_table.cellWidget(0, 4)
    check("زر🗑 في الصف0", isinstance(b0, QPushButton) and b0.text() == "🗑")
    b0.click()
    app.processEvents()
    check("النقر يحذف السطر", len(win.cart) == 1 and win.cart[0]["name"] == "صنف ب")

    win.goto_page(9)
    app.processEvents()
    ws = win.ws_page
    ws.cart = [
        {"id": p["id"], "name": "جملة أ", "price": 8.0, "qty": 5, "unit": "كيس"},
        {"id": p["id"] + 1, "name": "جملة ب", "price": 9.0, "qty": 3, "unit": "كيس"},
    ]
    ws.refresh()
    app.processEvents()
    check("جملة:5 أعمدة", ws.tbl.columnCount() == 5)
    wb = ws.tbl.cellWidget(1, 4)
    check("زر🗑 في الجملة", isinstance(wb, QPushButton) and wb.text() == "🗑")
    wb.click()
    app.processEvents()
    check("النقر يحذف سطر الجملة",
          len(ws.cart) == 1 and ws.cart[0]["name"] == "جملة أ")
    ws.clear()

    # =====3 خيار الفاتورة الحرارية =====
    print("[3] خيار حراري في شاشة الدفع")
    db.set_setting("print_thermal", "0")
    dlg = PayDialog(100.0, "ar", None, None)
    chks = dlg.findChildren(QCheckBox)
    check("مربع «طباعة حرارية» موجود",
          any("حرارية" in c.text() for c in chks), str([c.text() for c in chks]))
    check("غير محدّد عند الإعداد0", not dlg.thermal_chk.isChecked())
    check("values() ما زال ثنائياً", len(dlg.values()) == 2)
    db.set_setting("print_thermal", "1")
    dlg2 = PayDialog(100.0, "ar", None, None)
    check("الإعداد1 يُحمّل محدّداً", dlg2.thermal_chk.isChecked())
    db.set_setting("print_thermal", "0")
    dlg.close()
    dlg2.close()

    # =====4 الفاتورة الحرارية =====
    print("[4] فاتورة حرارية80مم")
    import receipt
    sale, items = receipt.sample_sale()
    html = receipt.thermal_receipt_html(sale, items, "كاشير", "ar")
    check("رأس المحل", "ALASIL POS" in html)
    check("رقم الفاتورة", "INV-MODEL-001" in html)
    check("بنود", "استشارة" in html)
    check("إجمالي بارز", "الإجمالي" in html and "3,195.00" in html)
    check("QR", "<img" in html and "qr" in html.lower())
    check("شكر", "شكراً" in html)
    # معايرة: محاكاة نافذة الطباعة + طباعة فعلية على QPrinter وهمي
    class _FakeDlg:
        Accepted = 1

        def __init__(self, *a, **k):
            pass

        def exec(self):
            return _FakeDlg.Accepted
    with mock.patch.object(receipt, "QPrintDialog", _FakeDlg):
        okp = receipt.print_thermal_receipt(None, sale, items, "كاشير", "ar")
    check("print_thermal_receipt يُرجع True", okp is True, str(okp))
    saved = Path(os.environ["APPDATA"]) / "ALASIL" / "receipts" / "INV-MODEL-001.thermal.html"
    check("نسخة HTML محفوظة", saved.is_file() and saved.stat().st_size > 500)

    print(f"\nRESULT: PASS={PASS} FAIL={FAIL}")
    print("ALL OK" if FAIL == 0 else "HAS FAILURES")
    return FAIL


if __name__ == "__main__":
    sys.exit(main())
