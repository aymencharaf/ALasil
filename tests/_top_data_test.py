"""اختبار ملف «top data» — قواعد بيانات اختصاص النشاط (كل نشاط قاعدة مستقلة).

يفحص: الإنشاء التلقائي، الصيغة، تعديل المطور، الرجوع للمصدر القديم،
الملف التالف، التطبيق الفعلي على قاعدة البيانات، والواجهة.
"""

import hashlib
import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(tempfile.mkdtemp(prefix="topdata_test_"))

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

    real_top = ROOT / "top data.json"
    real_legacy = ROOT / "business_types.json"
    top_backup = real_top.read_bytes() if real_top.is_file() else None
    legacy_hash = hashlib.md5(real_legacy.read_bytes()).hexdigest() \
        if real_legacy.is_file() else None

    # ملف مؤقت معزول للاختبار
    tmp_dir = Path(tempfile.mkdtemp(prefix="topdata_file_"))
    tmp_top = tmp_dir / "top data.json"
    orig_candidates = db._top_data_candidates
    orig_write = db._write_top_data
    orig_dir = db._top_data_dir
    # عزل المجلد: مجلد مؤقت غير موجود → يسقط الترحيل للملف المفرد المُرقّع
    db._top_data_dir = lambda: tmp_dir / "top data"
    db._top_data_candidates = lambda: (tmp_top,)
    db._write_top_data = (
        lambda items: (tmp_top.write_text(
            json.dumps({"version": 1, "databases": {
                t["id"]: {k: t[k] for k in
                          ("name_ar", "name_fr", "emoji", "categories", "units")}
                for t in items}},
                ensure_ascii=False, indent=2), encoding="utf-8"))
    )

    try:
        # ----------1 الإنشاء التلقائي ----------
        print("[1] الإنشاء من المصدر القديم")
        check("الملف غير موجود مسبقاً", not tmp_top.is_file())
        types = db.load_business_types()
        check("قُرئت10 أنشطة", len(types) == 10, str(len(types)))
        check("الملف أُنشئ تلقائياً", tmp_top.is_file())
        data = json.loads(tmp_top.read_text(encoding="utf-8"))
        dbs = data.get("databases") or {}
        check("صيغة version + databases", data.get("version") == 1 and isinstance(dbs, dict))
        check("كل نشاط قاعدة مستقلة (food/grocery…)",
              all(k in dbs for k in ("food", "grocery", "clothing", "bakery")),
              str(list(dbs.keys())[:5]))
        check("مواد غذائية قاعدة ب9 تصنيفات",
              len(dbs.get("food", {}).get("categories", [])) == 9)
        check("خرداوات قاعدة ب8 تصنيفات",
              len(dbs.get("grocery", {}).get("categories", [])) == 8)
        check("لكل قاعدة وحداتها",
              isinstance(dbs.get("food", {}).get("units"), list)
              and len(dbs["food"]["units"]) > 0)

        # ----------2 شكل الإرجاع (توافق الواجهة) ----------
        print("[2] توافق الاستهلاك")
        t0 = next(t for t in types if t["id"] == "food")
        check("الحقول المطلوبة كاملة",
              all(k in t0 for k in ("id", "name_ar", "name_fr", "emoji",
                                    "categories", "units")))
        check("تصنيفات مُنظَّفة (name/color)",
              all(c.get("name_ar") and c.get("color") for c in t0["categories"]))

        # ----------3 تعديل المطور على الملف ----------
        print("[3] تعديل المطور")
        dbs["food"]["categories"].append(
            {"name_ar": "分类تجريبية", "name_fr": "Test", "color": "#FF00FF", "emoji": "🧪"})
        tmp_top.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                           encoding="utf-8")
        types2 = db.load_business_types()
        f2 = next(t for t in types2 if t["id"] == "food")
        check("التعديل يظهر فوراً", len(f2["categories"]) == 10,
              str(len(f2["categories"])))

        # ----------4 الرجوع للمصدر القديم ----------
        print("[4] الرجوع للقديم")
        tmp_top.unlink()
        types3 = db.load_business_types()
        check("أُعيد الترحيل من business_types.json", len(types3) == 10,
              str(len(types3)))
        check("الملف أُعيد إنشاؤه", tmp_top.is_file())

        # ----------5 ملف تالف ----------
        print("[5] ملف تالف")
        tmp_top.write_text("{ تالف", encoding="utf-8")
        types4 = db.load_business_types()
        check("أُعيد الترحيل بعد التلف", len(types4) == 10, str(len(types4)))
        corrupts = list(tmp_dir.glob("top data.corrupt-*.json"))
        check("التالف حُفظ كأرشيف", len(corrupts) == 1, str(corrupts))

        # ----------6 التطبيق الفعلي ----------
        print("[6] تطبيق الاختصاص على قاعدة البيانات")
        stats = db.apply_business_type("food", admin_user_id=1)
        check("أُضيفت تصنيفات", stats["added"] > 0, str(stats))
        check("نسخة احتياطية أُخذت", bool(stats.get("backup")))
        active = db.get_setting("active_specialty", "")
        check("active_specialty = food", active == "food", active)
        conn = db.get_conn()
        names = {r[0] for r in conn.execute(
            "SELECT name_ar FROM categories").fetchall()}
        conn.close()
        check("تصنيفات الغذائية في DB", "مواد غذائية" in names and "مشروبات" in names)

        # ----------7 المصدر القديم لم يتغيّر ----------
        print("[7] سلامة المصدر القديم")
        now_hash = hashlib.md5(real_legacy.read_bytes()).hexdigest()
        check("business_types.json لم يتغيّر", now_hash == legacy_hash)

        # ----------9 مجلد top data: ملف مستقل لكل نشاط ----------
        print("[9] مجلد top data")
        folder9 = tmp_dir / "top data folder"
        db._top_data_dir = lambda: folder9
        db._write_top_data = orig_write  # الدالة الحقيقية
        db._write_top_data(types)       # types =10 أنشطة
        files9 = [f for f in folder9.glob("*.json") if ".corrupt-" not in f.name]
        check("المجلد أُنشئ بملف لكل نشاط (10)", len(files9) == 10,
              str(len(files9)))
        food_file = folder9 / "مواد غذائية.json"
        check("ملف «مواد غذائية.json» موجود", food_file.is_file())
        fdata = json.loads(food_file.read_text(encoding="utf-8"))
        check("محتوى الملف = قاعدة النشاط (id+تصنيفات+وحدات)",
              fdata.get("id") == "food"
              and len(fdata.get("categories", [])) == 9
              and isinstance(fdata.get("units"), list), str(fdata.get("id")))
        # القراءة من المجلد (مع عزل الملف المفرد لتأكد أن المصدر هو المجلد)
        db._top_data_candidates = lambda: (tmp_dir / "missing-single.json",)
        types9 = db.load_business_types()
        check("القراءة من المجلد =10", len(types9) == 10, str(len(types9)))
        # ملف تالف داخل المجلد: أرشيف + بقاء البقية
        (folder9 / "broken.json").write_text("{ تالف", encoding="utf-8")
        types9b = db.load_business_types()
        corrupts9 = list(folder9.glob("*.corrupt-*.json"))
        check("تالف المجلد حُفظ كأرشيف", len(corrupts9) == 1,
              str(corrupts9))
        check("بقية الأنشطة سليمة (10)", len(types9b) == 10,
              str(len(types9b)))
        # إعادة الترقيعات
        db._top_data_candidates = orig_candidates
        db._write_top_data = orig_write
        db._top_data_dir = orig_dir

        # ----------8 الواجهة ----------
        print("[8] الواجهة")
        db._top_data_candidates = orig_candidates
        db._write_top_data = orig_write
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
        win.goto_page(8)  # الإعدادات
        app.processEvents()
        from PySide6.QtWidgets import QPushButton, QListWidget
        from PySide6.QtCore import QTimer
        btn = win.findChild(QPushButton, "loadDbBtn")
        check("زر «تحميل قاعدة البيانات» موجود", btn is not None)
        # فتح النافذة وفحص محتواها (تُغلق تلقائياً أثناء exec)
        found = {}

        def peek():
            for d in app.topLevelWidgets():
                if (d.windowTitle() == "تحميل قاعدة البيانات — ملف top data"
                        and d.isVisible()):
                    lw = d.findChild(QListWidget)
                    found["count"] = lw.count() if lw else -1
                    found["title"] = d.windowTitle()
                    d.close()
                    break

        if btn is not None:
            QTimer.singleShot(400, peek)
            btn.click()
        check("النافذة تعرض10 قواعد من ملف top data",
              found.get("count") == 10, str(found))
        check("زر فتح الملف داخل النافذة",
              found.get("title") == "تحميل قاعدة البيانات — ملف top data")
        win.close()

        print(f"\nRESULT: PASS={PASS} FAIL={FAIL}")
        print("ALL OK" if FAIL == 0 else "HAS FAILURES")
        return FAIL
    finally:
        db._top_data_candidates = orig_candidates
        db._write_top_data = orig_write
        db._top_data_dir = orig_dir
        if top_backup is not None:
            real_top.write_bytes(top_backup)


if __name__ == "__main__":
    try:
        sys.exit(1 if main() else 0)
    except Exception:
        traceback.print_exc()
        sys.exit(2)
