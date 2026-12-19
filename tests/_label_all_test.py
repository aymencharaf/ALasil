"""اختبار زر «تحديد الكل» في نافذة طباعة ملصقات الباركود.

يفحص: وجود مربع «تحديد الكل» · تعطيل مربع المنتج عند التحديد ·
خطة الطباعة (منتج×كمية مقابل كل المنتجات×كمية) · نص الحساب · المعاينة.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["APPDATA"] = str(Path(tempfile.mkdtemp(prefix="alasil_lbl_")))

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
    from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox
    from PySide6.QtGui import QFont
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(QFont("Sans Serif", 10))

    from barcode_label import LabelPrintDialog

    products = [
        {"id": 1, "barcode": "6130001", "sku": "S1", "name_ar": "أرز", "price": 100.0},
        {"id": 2, "barcode": "6130002", "sku": "S2", "name_ar": "سكر", "price": 50.0},
        {"id": 3, "barcode": "6130003", "sku": "S3", "name_ar": "شاي", "price": 30.0},
    ]

    print("[1] وجود مربع تحديد الكل")
    dlg = LabelPrintDialog(None, products=products)
    boxes = dlg.findChildren(QCheckBox)
    check("مربع واحد على الأقل", len(boxes) >= 1)
    allb = dlg.all_check
    check("النص «تحديد الكل»", "تحديد الكل" in allb.text(), allb.text())
    check("غير محدّد افتراضياً", not allb.isChecked())

    print("[2] الوضع العادي — منتج واحد × الكمية")
    dlg.combo.setCurrentIndex(0)
    dlg.qty.setValue(4)
    plan = dlg._plan()
    check("خطة =4 ملصقات للمنتج الأول", len(plan) == 4, str(len(plan)))
    check("كلها منتج واحد", all(p["id"] == 1 for p in plan))
    check("مربع المنتج مفعّل", dlg.combo.isEnabled())

    print("[3] تحديد الكل — كل المنتجات × الكمية")
    allb.setChecked(True)
    app.processEvents()
    check("مربع المنتج معطّل", not dlg.combo.isEnabled())
    plan = dlg._plan()
    check("خطة =3×4 =12 ملصقاً", len(plan) == 12, str(len(plan)))
    check("كل المنتجات ممثلة", {p["id"] for p in plan} == {1, 2, 3},
          str({p["id"] for p in plan}))
    check("نص الحساب صحيح", "12 ملصق" in dlg.all_hint.text(), dlg.all_hint.text())
    check("المعاينة موجودة", dlg.preview.pixmap() is not None
          and not dlg.preview.pixmap().isNull())

    print("[4] تغيير الكمية يحدّث الحساب")
    dlg.qty.setValue(5)
    app.processEvents()
    check("3×5 =15", "15 ملصق" in dlg.all_hint.text(), dlg.all_hint.text())
    check("الخطة15", len(dlg._plan()) == 15, str(len(dlg._plan())))

    print("[5] إلغاء التحديد يعود للوضع العادي")
    allb.setChecked(False)
    app.processEvents()
    check("مربع المنتج مفعّل مجدداً", dlg.combo.isEnabled())
    check("الخطة =5 لمنتج وحيد", len(dlg._plan()) == 5, str(len(dlg._plan())))
    check("الحساب فارغ", dlg.all_hint.text() == "")

    print("[6] منتجات فارغة → بلا خطة")
    empty = LabelPrintDialog(None, products=[])
    check("خطة فارغة", empty._plan() == [])
    empty.all_check.setChecked(True)
    check("حتى مع تحديد الكل", empty._plan() == [])

    dlg.close()
    empty.close()
    print(f"\nRESULT: PASS={PASS} FAIL={FAIL}")
    print("ALL OK" if FAIL == 0 else "HAS FAILURES")
    return FAIL


if __name__ == "__main__":
    sys.exit(main())
