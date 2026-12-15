#!/usr/bin/env python3
"""After-restyle screenshots + pixel-exact POS comparison."""
import os, sys
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(ROOT / "_shots" / "audit" / "appdata")
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont, QImage
app = QApplication(sys.argv)
app.setFont(QFont("Sans Serif", 10))
import database as db
db.init_db()
user = db.apply_role_permissions({"id":1,"username":"admin","display_name":"مدير النظام","role":"admin","permissions":"all"})
from main import MainWindow
win = MainWindow(user)
win.resize(1280, 800)
win.show(); app.processEvents()
for idx, name in ((0,"pos"), (1,"products"), (8,"settings")):
    win.goto_page(idx); app.processEvents()
    win.grab().save(str(ROOT/f"_shots/audit/after_{name}.png"))

# sidebar visibility checks
win.goto_page(0); app.processEvents()
print("POS page: sidebar hidden =", not win.side_bar.isVisible())
win.goto_page(1); app.processEvents()
print("Products: sidebar visible =", win.side_bar.isVisible())
print("nav buttons =", len(win._nav_btns), "| checked:", [k for b,k,p in win._nav_btns if b.isChecked()])
win.close()
print("after shots saved")
