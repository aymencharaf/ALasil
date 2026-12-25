#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Smoke test: open MainWindow, visit every page, capture screenshots, exercise core flows."""
import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]  # repo root (this file lives in tests/)
sys.path.insert(0, str(ROOT))

# isolate ALL user data (DB, receipts, cards) into a temp APPDATA
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_smoke_")))

OUT = ROOT / "_shots"
OUT.mkdir(exist_ok=True)

from PySide6.QtWidgets import QApplication, QTableWidget, QLabel, QPushButton, QGroupBox, QScrollArea
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QFont

import database as db

errors = []


def main():
    app = QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))
    try:
        db.init_db()
    except Exception:
        traceback.print_exc()

    user = {"id": 1, "username": "admin", "display_name": "مدير النظام", "role": "admin", "permissions": "all"}
    user = db.apply_role_permissions(user)

    from main import MainWindow

    win = MainWindow(user)
    win.resize(1280, 800)
    win.show()
    app.processEvents()

    # Visit every page in the stack
    n = win.pages.count()
    names = ["pos", "products", "cats", "sales", "reports", "customers", "specs", "admin", "settings", "wholesale",
             "reminders", "dashboard"]
    for i in range(n):
        try:
            win.goto_page(i)
            app.processEvents()
            win._relayout()
            app.processEvents()
            w = win.pages.widget(i)
            w.grab().save(str(OUT / f"page_{i}_{names[i] if i < len(names) else 'x'}.png"))
        except Exception as e:
            errors.append(f"page {i}: {e}")
            traceback.print_exc()

    # Settings: admin-only password section + scrolled screenshot
    try:
        win.goto_page(8)
        app.processEvents()
        page8 = win.pages.widget(8)
        groups = [g for g in page8.findChildren(QGroupBox) if "كلمات مرور" in g.title()]
        assert groups, "admin should see password section"
        scr = page8.findChild(QScrollArea)
        assert scr, "settings scroll area missing"
        scr.verticalScrollBar().setValue(scr.verticalScrollBar().maximum())
        app.processEvents()
        page8.grab().save(str(OUT / "page_8_settings_bottom.png"))
    except Exception as e:
        errors.append(f"settings pw section: {e}")
        traceback.print_exc()

    # Settings: business-types (specialty) section — presence only, never apply here
    try:
        win.goto_page(8)
        app.processEvents()
        page8 = win.pages.widget(8)
        groups = [g for g in page8.findChildren(QGroupBox) if "تغيير قاعدة البيانات" in g.title()]
        assert groups, "admin should see business-types section"
        load_btn = groups[0].findChild(QPushButton, "loadDbBtn")
        assert load_btn and "تحميل قاعدة البيانات" in load_btn.text(), \
            "load-database button should exist"
        scr = page8.findChild(QScrollArea)
        if scr:
            scr.verticalScrollBar().setValue(0)
            app.processEvents()
        groups[0].grab().save(str(OUT / "settings_business_types.png"))
    except Exception as e:
        errors.append(f"settings bt section: {e}")
        traceback.print_exc()

    # Back to POS: add product to cart
    try:
        win.goto_page(0)
        app.processEvents()
        prods = db.fetch_products(1, "")
        assert prods, "no demo products"
        win.add_to_cart(prods[0])
        win.add_to_cart(prods[0], 2)
        app.processEvents()
        assert len(win.cart) == 1 and win.cart[0]["qty"] == 3, f"cart wrong: {win.cart}"
        sub, disc, tax, total = win.cart_totals()
        assert abs(sub - prods[0]["price"] * 3) < 0.01, f"totals wrong {sub}"
        win.refresh_cart()
        app.processEvents()
        win.grab().save(str(OUT / "pos_with_cart.png"))
        # clear cart
        win.clear_cart()
        assert len(win.cart) == 0
    except Exception as e:
        errors.append(f"cart flow: {e}")
        traceback.print_exc()

    # Search / filter
    try:
        win.search.setText("أ")
        app.processEvents()
        win.search.setText("")
        app.processEvents()
    except Exception as e:
        errors.append(f"search: {e}")
        traceback.print_exc()

    # Language switch
    try:
        win.set_lang("fr")
        app.processEvents()
        win.grab().save(str(OUT / "pos_fr.png"))
        win.set_lang("ar")
        app.processEvents()
    except Exception as e:
        errors.append(f"lang: {e}")
        traceback.print_exc()

    # Font size theme change
    try:
        win.apply_theme(22)
        app.processEvents()
        win.grab().save(str(OUT / "font22.png"))
        win.apply_theme(18)
        app.processEvents()
    except Exception as e:
        errors.append(f"theme: {e}")
        traceback.print_exc()

    # Table row counts sanity on data pages
    try:
        win.goto_page(1)
        app.processEvents()
        assert win.prod_table.rowCount() == len(db.all_products()), "products table mismatch"
        win.goto_page(3)
        app.processEvents()
        assert win.sales_table.rowCount() == len(db.recent_sales(200)), "sales table mismatch"
    except Exception as e:
        errors.append(f"tables: {e}")
        traceback.print_exc()

    win.close()
    print("=== SMOKE RESULT ===")
    if errors:
        print(f"FAIL ({len(errors)}):")
        for e in errors:
            print(" -", e)
        sys.exit(1)
    print("ALL OK")


if __name__ == "__main__":
    main()
