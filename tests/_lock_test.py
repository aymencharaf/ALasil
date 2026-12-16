"""اختبار شاشة قفل البرنامج بالصورة الرسمية.

يفحص: وجود الصورة، رسمها كخلفية، رمز خاطئ/صحيح (PIN + كلمة سر)،
ودورة lock_pos (إخفاء/إظهار أو إغلاق).
"""

import os
import sys
import tempfile
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(tempfile.mkdtemp(prefix="lock_test_"))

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
    import database as db
    db.init_db()

    # ----------1 الصورة في المخزون ----------
    print("[1] الصورة")
    img_path = ROOT / "assets" / "lock_bg.png"
    check("assets/lock_bg.png موجود", img_path.is_file(), str(img_path))
    from PySide6.QtGui import QPixmap, QFont
    from PySide6.QtWidgets import QApplication, QDialog
    from PySide6.QtCore import Qt
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))
    pm = QPixmap(str(img_path))
    check("الصورة تُحمَّل كـQPixmap", not pm.isNull() and pm.width() > 500,
          f"{pm.width()}x{pm.height()}")

    # ----------2 شاشة القفل: الخلفية تُرسم ----------
    print("[2] شاشة القفل")
    user = db.apply_role_permissions(
        {"id": 1, "username": "admin", "display_name": "م",
         "role": "admin", "permissions": "all"})
    from main import LockScreen, MainWindow
    scr = LockScreen(user)
    scr.resize(1280, 800)
    scr.show()
    app.processEvents()
    shot = scr.grab()
    check("الشاشة تعرض اللوحة (لا خلفية مسطحة)",
          shot.width() > 800 and shot.height() > 500)
    # فحص ألوان الصورة: أزرق غني + ذهبي
    img = shot.toImage()
    blue = gold = 0
    for y in range(0, img.height(), 4):
        for x in range(0, img.width(), 4):
            c = img.pixelColor(x, y)
            r, g, b = c.red(), c.green(), c.blue()
            if b > 70 and b > r + 30 and b > g + 15:
                blue += 1
            if r > 150 and g > 110 and b < 110 and r > b + 60:
                gold += 1
    check("خلفية زرقاء من الصورة", blue > 500, str(blue))
    check("لمسات ذهبية من الصورة", gold > 50, str(gold))
    out = ROOT / "_shots" / "lock_screen.png"
    out.parent.mkdir(exist_ok=True)
    shot.save(str(out))

    # ----------3 رمز خاطئ ----------
    print("[3] رمز خاطئ")
    scr.pin.setText("9999")
    scr.try_unlock()
    check("مرفوض + رسالة خطأ",
          scr.result() != QDialog.Accepted and "غير صحيح" in scr.status.text(),
          scr.status.text())
    check("الحقل يُمسح بعد الخطأ", scr.pin.text() == "")

    # ----------4 PIN صحيح ----------
    print("[4] PIN صحيح")
    db.update_user_pin(1, "2468")
    scr.pin.setText("2468")
    scr.try_unlock()
    check("قبول بـPIN", scr.result() == QDialog.Accepted, str(scr.result()))

    # ----------5 كلمة سر (بديل للمستخدم بلا PIN) ----------
    print("[5] كلمة سر")
    db.update_user_pin(1, "")  # بلا PIN أصلاً
    scr2 = LockScreen(user)
    scr2.pin.setText("admin")
    scr2.try_unlock()
    check("قبول بكلمة السر", scr2.result() == QDialog.Accepted,
          str(scr2.result()))
    scr3 = LockScreen(user)
    scr3.pin.setText("خطأ")
    scr3.try_unlock()
    check("كلمة سر خاطئة مرفوضة", scr3.result() != QDialog.Accepted)

    # ----------6 دورة lock_pos الكاملة ----------
    print("[6] lock_pos")
    win = MainWindow(user)
    win._suppress_rem_check = True
    win.resize(1280, 800)
    win.show()
    app.processEvents()
    import main as main_mod
    orig_exec = main_mod.LockScreen.exec
    try:
        main_mod.LockScreen.exec = lambda self: QDialog.Accepted
        win.lock_pos()
        app.processEvents()
        check("نجاح الفتح → البرنامج ظاهر (الجلسة حيّة)",
              win.isVisible(), str(win.isVisible()))
        main_mod.LockScreen.exec = lambda self: QDialog.Rejected
        win.lock_pos()
        app.processEvents()
        check("اختيار إغلاق → يُغلق البرنامج (السلوك القديم محفوظ)",
              not win.isVisible(), str(win.isVisible()))
    finally:
        main_mod.LockScreen.exec = orig_exec

    print(f"\nRESULT: PASS={PASS} FAIL={FAIL}")
    print("ALL OK" if FAIL == 0 else "HAS FAILURES")
    return FAIL


if __name__ == "__main__":
    try:
        sys.exit(1 if main() else 0)
    except Exception:
        traceback.print_exc()
        sys.exit(2)
