"""لقطة نافذة «تحميل قاعدة البيانات» — _shots/load_db_dialog.png"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(tempfile.mkdtemp(prefix="loaddb_shot_"))
from PySide6.QtWidgets import QApplication, QListWidget, QPushButton
from PySide6.QtGui import QFont
from PySide6.QtCore import QTimer, Qt
import database as db
db.init_db()
user = db.apply_role_permissions({"id":1,"username":"admin","display_name":"م","role":"admin","permissions":"all"})
from main import MainWindow
app = QApplication.instance() or QApplication(sys.argv)
app.setFont(QFont("Sans Serif", 10))
w = MainWindow(user)
w._suppress_rem_check = True
w.resize(1280, 800); w.show(); app.processEvents()
w.goto_page(8); app.processEvents()
out = ROOT / "_shots" / "load_db_dialog.png"
def snap():
    for d in app.topLevelWidgets():
        if d.windowTitle() == "تحميل قاعدة البيانات — ملف top data" and d.isVisible():
            # تحديد «مواد غذائية» لعرض السطر المحدد
            lw = d.findChild(QListWidget)
            if lw:
                for i in range(lw.count()):
                    if lw.item(i).data(Qt.UserRole) == "food":
                        lw.setCurrentRow(i); break
            d.grab().save(str(out))
            print("SAVED", out)
            d.close()
            return
    print("DIALOG NOT FOUND")
btn = w.findChild(QPushButton, "loadDbBtn")
QTimer.singleShot(500, snap)
btn.click()
