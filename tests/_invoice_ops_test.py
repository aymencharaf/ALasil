"""اختبار زر حذف الفاتورة وزر الإرجاع في قسم الفواتير.

db: بيع ينقص المخزون → delete_sale يعيده ويحذف الفاتورة ·
    return_sale يعيده ويعلّم الفاتورة «مرتجعة» · المرتجع لا يُحذف.
UI: جدول الفواتير9 أعمدة مع زر🗑 · أزرار قسم الفاتورة
    (إرجاع + حذف) · النقر على الحذف يزيل الفاتورة.
"""
import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_inv_")))

import database as db  # noqa: E402


def ok(msg):
    print(f"OK: {msg}")


def main():
    db.init_db()
    user = db.apply_role_permissions(
        {"id": 1, "username": "admin", "display_name": "مدير النظام",
         "role": "admin", "permissions": "all"}
    )

    # ===== db: حذف الفاتورة يعيد المخزون =====
    prods = db.fetch_products()
    p = prods[0]
    conn = db.get_conn()
    conn.execute("UPDATE products SET stock=10 WHERE id=?", (p["id"],))
    conn.commit()
    conn.close()
    before = db.get_product(p["id"])["stock"]

    item = {"id": p["id"], "name": p["name_ar"], "qty": 3, "price": p["price"], "cost": p.get("cost") or 0}
    inv1 = db.save_sale(user["id"], [item], item["price"] * 3, 0, 0,
                        item["price"] * 3, item["price"] * 3, 0, "cash")
    mid = db.get_product(p["id"])["stock"]
    assert mid == before - 3, f"sale must decrement stock: {before} -> {mid}"
    ok("sale decrements stock")

    assert db.delete_sale(inv1) is True
    after = db.get_product(p["id"])["stock"]
    assert after == before, f"delete must restore stock: {before} -> {after}"
    sale, _ = db.get_sale_by_invoice(inv1)
    assert not sale, "invoice must be gone after delete"
    ok("delete_sale restores stock + removes invoice")

    # ===== db: الإرجاع يعيد المخزون ويعلّم «مرتجع» =====
    inv2 = db.save_sale(user["id"], [item], item["price"] * 3, 0, 0,
                        item["price"] * 3, item["price"] * 3, 0, "cash")
    assert db.get_product(p["id"])["stock"] == before - 3
    assert db.return_sale(inv2) is True
    sale2, _ = db.get_sale_by_invoice(inv2)
    assert sale2["status"] == "returned"
    assert db.get_product(p["id"])["stock"] == before, "return must restore stock"
    ok("return_sale restores stock + marks returned")

    # ===== db: الفاتورة المرتجعة لا تُحذف (منع إزدواج المخزون) =====
    assert db.delete_sale(inv2) is False, "returned invoice must not be deletable"
    assert db.get_product(p["id"])["stock"] == before, "stock unchanged by blocked delete"
    ok("returned invoice delete is blocked")

    # ===== UI: جدول الفواتير + أزرار القسم =====
    from PySide6.QtWidgets import QApplication, QPushButton, QTableWidget
    from PySide6.QtGui import QFont
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))
    from main import MainWindow
    win = MainWindow(user)
    win.resize(1280, 720)
    win.show()
    app.processEvents()
    win.goto_page(3)  # الفواتير
    app.processEvents()

    assert win.sales_table.columnCount() == 9, "sales table must have 9 columns"
    hdr = [win.sales_table.horizontalHeaderItem(c).text() for c in range(9)]
    assert hdr[-1] == "حذف", f"last column must be حذف: {hdr}"
    ok("sales table has حذف column")

    # زر🗑 لكل صف + أزرار قسم الفاتورة
    win.reload_sales_table()
    app.processEvents()
    if win.sales_table.rowCount() > 0:
        w = win.sales_table.cellWidget(0, 8)
        assert isinstance(w, QPushButton) and w.text() == "🗑", "delete button per row"
        ok("per-row delete button exists")
        # مرتجع → زر الحذف معطّل
        rows = win._sales_rows
        for i, s in enumerate(rows):
            btn = win.sales_table.cellWidget(i, 8)
            if s.get("status") == "returned":
                assert not btn.isEnabled(), "delete disabled for returned"
        ok("delete disabled for returned rows")

    texts = [b.text() for b in win.findChildren(QPushButton)]
    assert any("حذف الفاتورة" in t for t in texts), "detail delete button missing"
    assert any("إرجاع الفاتورة" in t for t in texts), "detail return button missing"
    ok("detail-section buttons exist (إرجاع + حذف)")

    # ===== UI: النقر على الحذف يزيل الفاتورة (بتأكيد مُزыйَل) =====
    item2 = dict(item, qty=2)
    inv3 = db.save_sale(user["id"], [item2], item2["price"] * 2, 0, 0,
                        item2["price"] * 2, item2["price"] * 2, 0, "cash")
    win.reload_sales_table()
    app.processEvents()
    before_n = win.sales_table.rowCount()
    stock_before = db.get_product(p["id"])["stock"]
    from PySide6.QtWidgets import QMessageBox
    with mock.patch("main.QMessageBox.question", return_value=QMessageBox.Yes), \
         mock.patch("main.QMessageBox.information"):
        win.delete_invoice(inv3)
    app.processEvents()
    assert not db.get_sale_by_invoice(inv3)[0], "invoice deleted via UI"
    assert db.get_product(p["id"])["stock"] == stock_before + 2, "stock restored via UI"
    assert win.sales_table.rowCount() == before_n - 1, "row removed from table"
    ok("UI delete_invoice removes row + restores stock")

    # ===== UI: أزرار نماذج الفاتورة =====
    from PySide6.QtWidgets import QDialog, QTextBrowser
    from PySide6.QtCore import QTimer
    assert len(win._tpl_btns) == 5, "5 template buttons"
    navy = dict(win._tpl_btns)["navy"]
    teal = dict(win._tpl_btns)["teal"]
    opened = {}

    def peek_tpl():
        for d in app.topLevelWidgets():
            if isinstance(d, QDialog) and d.isVisible() \
                    and d.windowTitle().startswith("فاتورة"):
                br = d.findChild(QTextBrowser)
                html = br.toHtml() if br else ""
                opened["title"] = d.windowTitle()
                opened["navy"] = "#0f1f4b" in html
                d.close()
                return

    QTimer.singleShot(400, peek_tpl)
    navy.click()
    app.processEvents()
    assert win.inv_tpl == "navy", "inv_tpl updated on click"
    assert db.get_setting("invoice_template") == "navy", "setting saved"
    assert navy.isChecked() and not teal.isChecked(), "checked states"
    assert "#f2c14e" in navy.styleSheet(), "selected button visibly styled"
    assert "#f2c14e" not in teal.styleSheet(), "unselected not gold"
    assert opened.get("navy"), f"auto preview opens: {opened}"
    assert opened.get("title") == "فاتورة — نموذج الشركات", opened
    ok("template buttons: click → setting + gold style + auto preview")

    print("ALL OK")


if __name__ == "__main__":
    main()
