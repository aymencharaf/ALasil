"""اختبار اختصاصات المتجر كملف خاص بالمطور (specializations.json).

يفحص: الترحيل التلقائي من قاعدة البيانات، سلامة البيانات القديمة،
CRUD كاملاً على الملف، الصور والغلاف، ملف تالف مؤرشَف، والواجهة.
"""

import json
import os
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(tempfile.mkdtemp(prefix="specs_test_"))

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

    # حماية ملف المطور الحقيقي أثناء الاختبار
    real_path = ROOT / "specializations.json"
    backup = None
    if real_path.is_file():
        backup = real_path.read_bytes()

    # ملف مؤقت معزول لاختبارات الكتابة
    tmp_file = Path(tempfile.mkdtemp(prefix="specs_file_")) / "specializations.json"
    orig_path_fn = db._specs_path
    db._specs_path = lambda: tmp_file

    try:
        # ----------1 الترحيل من قاعدة البيانات ----------
        print("[1] الترحيل")
        conn = db.get_conn()
        n_db = conn.execute("SELECT COUNT(*) FROM specializations").fetchone()[0]
        n_img = conn.execute("SELECT COUNT(*) FROM spec_images").fetchone()[0]
        conn.close()
        check("يوجد اختصاصات قديمة في DB", n_db >= 1, str(n_db))
        specs = db.list_specs()
        check("الملف أُنشئ بعد أول قراءة", tmp_file.is_file())
        check("كل صفوف DB نُقلت للملف", len(specs) == n_db,
              f"{len(specs)} != {n_db}")
        data = json.loads(tmp_file.read_text(encoding="utf-8"))
        check("صيغة الملف صحيحة (version + specializations)",
              data.get("version") == 1 and isinstance(data.get("specializations"), list))
        check("البذور موجودة (خرداوات…)",
              any(s.get("name_ar") == "خرداوات" for s in specs))
        conn = db.get_conn()
        n_after = conn.execute("SELECT COUNT(*) FROM specializations").fetchone()[0]
        conn.close()
        check("بيانات DB القديمة لم تُمسّ", n_after == n_db, f"{n_after} != {n_db}")

        # ----------2 إضافة/تعديل ----------
        print("[2] إضافة وتعديل")
        nid = db.upsert_spec({"name_ar": "محل تجريبي", "name_fr": "Test",
                              "emoji": "🧪", "color": "#123456", "notes": "تجربة"})
        check("إضافة → id جديد", bool(nid) and db.get_spec(nid) is not None)
        check("العدد زاد", len(db.list_specs()) == n_db + 1)
        db.set_spec_cover(nid, "assets/cover.png")
        db.upsert_spec({"name_ar": "محل معدّل"}, sid=nid)
        s = db.get_spec(nid)
        check("التعديل يغيّر الاسم", s["name_ar"] == "محل معدّل")
        check("التعديل يحفظ الغلاف", s.get("cover") == "assets/cover.png",
              str(s.get("cover")))

        # ----------3 الصور ----------
        print("[3] الصور")
        i1 = db.add_spec_image(nid, "assets/a.png", "أولى")
        i2 = db.add_spec_image(nid, "assets/b.png", "ثانية")
        imgs = db.spec_images(nid)
        check("إضافة صورتين", len(imgs) == 2, str(len(imgs)))
        check("ترتيب تنازلي (الأحدث أولاً)",
              imgs and imgs[0]["id"] == i2 and imgs[1]["id"] == i1,
              str([m["id"] for m in imgs]))
        check("حقول الصورة (path/title)",
              imgs[0]["path"] == "assets/b.png" and imgs[0]["title"] == "ثانية")
        db.delete_spec_image(i1)
        check("حذف صورة", len(db.spec_images(nid)) == 1)

        # ----------4 حذف الاختصاص ----------
        print("[4] الحذف")
        db.delete_spec(nid)
        check("حذف الاختصاص", db.get_spec(nid) is None)
        check("البقية سليمة", len(db.list_specs()) == n_db)
        conn = db.get_conn()
        n_final = conn.execute("SELECT COUNT(*) FROM specializations").fetchone()[0]
        conn.close()
        check("DB ما زال سليماً بعد كل العمليات", n_final == n_db)

        # ----------5 ملف تالف: أرشيف + إعادة ترحيل ----------
        print("[5] ملف تالف")
        tmp_file.write_text("{ تالف", encoding="utf-8")
        specs2 = db.list_specs()
        check("أُعيد الترحيل بعد التلف", len(specs2) == n_db,
              str(len(specs2)))
        corrupts = list(tmp_file.parent.glob("specializations.corrupt-*.json"))
        check("الملف التالف حُفظ كأرشيف", len(corrupts) == 1, str(corrupts))

        # ----------6 الواجهة ----------
        print("[6] الواجهة")
        db._specs_path = orig_path_fn  # ترجع لملف المطور الحقيقي (قراءة فقط)
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QFont
        app = QApplication.instance() or QApplication(sys.argv)
        app.setFont(QFont("Sans Serif", 10))
        user = db.apply_role_permissions(
            {"id": 1, "username": "admin", "display_name": "م",
             "role": "admin", "permissions": "all"})
        from main import MainWindow
        win = MainWindow(user)
        win._suppress_rem_check = True
        win.resize(1280, 800)
        win.show()
        app.processEvents()
        win.goto_page(6)  # اختصاصات
        app.processEvents()
        cards = win.specs_grid.count()
        check("صفحة الاختصاصات تعرض البطاقات", cards >= 1, str(cards))
        check("اسم القائمة", win.nav_label("specs") == "اختصاصات")
        win.close()

        print(f"\nRESULT: PASS={PASS} FAIL={FAIL}")
        print("ALL OK" if FAIL == 0 else "HAS FAILURES")
        return FAIL
    finally:
        db._specs_path = orig_path_fn
        # استعادة ملف المطور الحقيقي كما كان
        if backup is not None:
            real_path.write_bytes(backup)
        elif real_path.is_file() and tmp_file.resolve() != real_path.resolve():
            pass  # لم يُنشأ ملف حقيقي → يبقى كما هو


if __name__ == "__main__":
    try:
        sys.exit(1 if main() else 0)
    except Exception:
        traceback.print_exc()
        sys.exit(2)
