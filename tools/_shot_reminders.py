"""لقطة صفحة تذكيرات الديون — _shots/reminders_page.png"""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(tempfile.mkdtemp(prefix="rem_shot_"))
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont
import database as db
db.init_db()
conn = db.get_conn()
conn.execute("INSERT INTO customers (code,name,phone,debt,credit_limit,created_at) VALUES ('A1','أحمد بن علي','0550123456',7500,20000,datetime('now'))")
conn.execute("INSERT INTO customers (code,name,phone,debt,credit_limit,created_at) VALUES ('A2','سارة مقرن','0661234567',3000,15000,datetime('now'))")
conn.execute("INSERT INTO customers (code,name,phone,debt,credit_limit,created_at) VALUES ('A3','منير شريف','0770112233',4000,10000,datetime('now'))")
conn.execute("INSERT INTO customers (code,name,phone,debt,credit_limit,created_at) VALUES ('A4','ليلى قادري','0555998877',0,5000,datetime('now'))")
conn.commit()
c1, c2, c3, c4 = [conn.execute(f"SELECT id FROM customers WHERE code='{x}'").fetchone()[0] for x in ("A1","A2","A3","A4")]
db.add_debt_reminder(c1, 7500, "2026-11-20", remind_date="2026-11-20")   # متأخر
db.add_debt_reminder(c2, 3000, "2026-11-28", remind_date="2026-11-28")   # حان اليوم
db.add_debt_reminder(c3, 4000, "2026-12-15", remind_date="2026-12-10")   # قادم
r4 = db.add_debt_reminder(c4, 0, "2026-12-01", remind_date="2026-12-01") # مسدد (debt=0)
db.stop_debt_reminder(r4, opt_out=True)
user = db.apply_role_permissions({"id":1,"username":"admin","display_name":"م","role":"admin","permissions":"all"})
from main import MainWindow
app = QApplication.instance() or QApplication(sys.argv)
app.setFont(QFont("Sans Serif", 10))
w = MainWindow(user)
w._suppress_rem_check = True
w.resize(1360, 860); w.show(); app.processEvents()
w.goto_page(10); app.processEvents()
w.resize(1360, 860); app.processEvents()
out = ROOT / "_shots" / "reminders_page.png"
out.parent.mkdir(exist_ok=True)
w.grab().save(str(out))
print("SAVED", out)
