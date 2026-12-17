"""لقطات إعادة التلوين: POS + الإعدادات — _shots/reskin_pos.png / reskin_settings.png"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(tempfile.mkdtemp(prefix="reskin_shot_"))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont
import database as db
db.init_db()
user = db.apply_role_permissions({"id":1,"username":"admin","display_name":"م","role":"admin","permissions":"all"})
from main import MainWindow
app = QApplication.instance() or QApplication(sys.argv)
app.setFont(QFont("Sans Serif", 10))
w = MainWindow(user)
w._suppress_rem_check = True
w.resize(1360, 860); w.show(); app.processEvents()
(w.grab()).save(str(ROOT/"_shots"/"reskin_pos.png")); print("pos saved")
w.goto_page(8); app.processEvents()
(w.grab()).save(str(ROOT/"_shots"/"reskin_settings.png")); print("settings saved")
w.goto_page(1); app.processEvents()
(w.grab()).save(str(ROOT/"_shots"/"reskin_products.png")); print("products saved")
